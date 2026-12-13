"use client";

import {
  AlertTriangle,
  Bookmark,
  BookmarkCheck,
  Briefcase,
  CheckCheck,
  ExternalLink,
  Flame,
  GraduationCap,
  MapPin,
  Sparkles,
  ThumbsUp,
  X,
} from "lucide-react";
import Link from "next/link";

import { CompanyAvatar } from "@/components/company-avatar";
import { DeadlineBadge } from "@/components/deadline-badge";
import { FitRing } from "@/components/fit-ring";
import { SkillChip } from "@/components/skill-chip";
import { SourceAttribution } from "@/components/source-attribution";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import type { MatchItemPublic, UserJobStatus } from "@/lib/api-client";
import {
  formatCompensation,
  formatDeadlineInfo,
  formatLocationLabel,
  formatPriorityMeta,
  getSafeExternalUrl,
} from "@/lib/job-format";
import { cn } from "@/lib/utils";

export interface OpportunityCardProps {
  item: MatchItemPublic;
  selected?: boolean;
  busyStatus?: boolean;
  onSelect?: (jobId: string) => void;
  onStatusChange: (jobId: string, nextStatus: UserJobStatus) => void;
}

export function OpportunityCard({
  item,
  selected = false,
  busyStatus = false,
  onSelect,
  onStatusChange,
}: OpportunityCardProps) {
  const { job } = item;
  const deadline = formatDeadlineInfo(job.deadline, job.deadline_source);
  const priorityMeta = formatPriorityMeta(item.priority, job.deadline, job.deadline_source);
  const applyHref = getSafeExternalUrl(job.apply_url);
  const compText = formatCompensation(job);
  const locationText = formatLocationLabel(job);

  const isSaved = item.user_status === "saved";
  const isApplied = item.user_status === "applied";

  const visibleMatched = (item.matched_skills ?? []).slice(0, 3);
  const visibleMissing = (item.missing_skills ?? []).slice(0, 2);
  const hiddenCount =
    Math.max(0, (item.matched_skills?.length ?? 0) - visibleMatched.length) +
    Math.max(0, (item.missing_skills?.length ?? 0) - visibleMissing.length);

  return (
    <Card
      data-testid={`opportunity-card-${job.id}`}
      className={cn(
        "transition-colors duration-150",
        selected
          ? "border-accent bg-accent-soft/20 ring-1 ring-accent/30"
          : "hover:border-accent/40",
      )}
    >
      <CardContent className="flex flex-col gap-4">
        {/* Header row: Avatar, Title/Company, FitRing */}
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 flex-1 items-start gap-3">
            <CompanyAvatar company={job.company} size="md" />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant={priorityMeta.variant}>
                  {priorityMeta.label === "Apply soon" ? (
                    <Flame className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  ) : priorityMeta.label === "Good fit" ? (
                    <ThumbsUp className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  )}
                  <span>{priorityMeta.label}</span>
                </Badge>

                <Badge variant="neutral">
                  {job.opportunity_type === "internship" ? (
                    <GraduationCap className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  ) : (
                    <Briefcase className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  )}
                  <span>{job.opportunity_type === "internship" ? "Internship" : "Entry role"}</span>
                </Badge>

                {item.llm_reranked ? (
                  <Badge variant="accent">
                    <Sparkles className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
                    <span>AI reviewed</span>
                  </Badge>
                ) : (
                  <Badge variant="neutral">
                    <span>Score match</span>
                  </Badge>
                )}
              </div>

              <h3 className="mt-2 min-w-0 text-[18px] font-semibold leading-[1.35] tracking-[-0.01em] text-text">
                {onSelect ? (
                  <button
                    type="button"
                    onClick={() => onSelect(job.id)}
                    className="hidden w-full text-left hover:text-accent cursor-pointer lg:line-clamp-2"
                  >
                    {job.title}
                  </button>
                ) : null}
                <Link
                  href={`/jobs/${job.id}`}
                  className={cn(
                    "line-clamp-2 hover:text-accent",
                    onSelect ? "lg:hidden" : "",
                  )}
                >
                  {job.title}
                </Link>
              </h3>

              <div className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[14px] text-text-muted">
                <span className="max-w-full truncate font-medium text-text">{job.company}</span>
                <SourceAttribution
                  job={job}
                  parens
                  className="shrink-0 text-[12px] text-text-muted"
                />
                <span className="inline-flex min-w-0 items-center gap-1">
                  <MapPin className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                  <span className="truncate">{locationText}</span>
                </span>
              </div>
            </div>
          </div>

          <FitRing score={item.final_score} size="sm" className="shrink-0" />
        </div>

        {/* Concise grounded reason preview */}
        {item.reasons && item.reasons.length > 0 ? (
          <p className="line-clamp-2 text-[14px] leading-[1.5] text-text-muted">
            {item.reasons[0]}
            {item.reasons[1] ? ` ${item.reasons[1]}` : ""}
          </p>
        ) : null}

        {/* Red flag callout if any */}
        {item.red_flags && item.red_flags.length > 0 ? (
          <div className="flex items-start gap-2 rounded-[8px] border border-warning/25 bg-warning-soft px-3 py-2 text-[12px] text-warning-text">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
            <span className="line-clamp-2">{item.red_flags[0]}</span>
          </div>
        ) : null}

        {/* Tier-2 notice when LLM cap reached */}
        {!item.llm_reranked && item.llm_unavailable_reason ? (
          <p className="text-[12px] text-text-muted">{item.llm_unavailable_reason}.</p>
        ) : null}

        {/* Skill chips */}
        {visibleMatched.length > 0 || visibleMissing.length > 0 ? (
          <div className="flex flex-wrap items-center gap-1.5">
            {visibleMatched.map((skill) => (
              <SkillChip key={`m-${skill}`} name={skill} variant="matched" />
            ))}
            {visibleMissing.map((skill) => (
              <SkillChip key={`x-${skill}`} name={skill} variant="missing" />
            ))}
            {hiddenCount > 0 ? (
              <span className="tabular-mono px-1.5 text-[12px] text-text-muted">
                +{hiddenCount} more
              </span>
            ) : null}
          </div>
        ) : null}

        {/* Metadata & Actions row */}
        <div className="flex flex-col gap-3 border-t border-border pt-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-wrap items-center gap-2">
            <DeadlineBadge
              daysRemaining={deadline.daysRemaining}
              confidence={deadline.confidence}
              formattedDate={deadline.formattedDate}
            />
            <span className="tabular-mono text-[12px] font-medium text-text-muted">
              {compText}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant={isSaved ? "primary" : "outline"}
              size="sm"
              disabled={busyStatus}
              aria-pressed={isSaved}
              onClick={() => onStatusChange(job.id, isSaved ? "new" : "saved")}
              className="min-h-[44px] sm:min-h-[36px]"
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
              size="sm"
              disabled={busyStatus}
              aria-pressed={isApplied}
              onClick={() => onStatusChange(job.id, isApplied ? "saved" : "applied")}
              className="min-h-[44px] sm:min-h-[36px]"
            >
              <CheckCheck className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
              <span>{isApplied ? "Applied" : "Mark applied"}</span>
            </Button>

            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={busyStatus}
              aria-label={`Dismiss ${job.title}`}
              onClick={() => onStatusChange(job.id, "dismissed")}
              className="min-h-[44px] sm:min-h-[36px]"
            >
              <X className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
              <span className="sr-only sm:not-sr-only">Dismiss</span>
            </Button>

            {applyHref ? (
              <Button asChild variant="outline" size="sm" className="min-h-[44px] sm:min-h-[36px]">
                <a href={applyHref} target="_blank" rel="noopener noreferrer">
                  <span>Apply</span>
                  <ExternalLink className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                </a>
              </Button>
            ) : null}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
