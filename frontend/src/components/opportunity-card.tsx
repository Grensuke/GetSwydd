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
import { useLocale, useTranslations } from "next-intl";

import { CompanyAvatar } from "@/components/company-avatar";
import { DeadlineBadge } from "@/components/deadline-badge";
import { FitRing } from "@/components/fit-ring";
import { SkillChip } from "@/components/skill-chip";
import { SourceAttribution } from "@/components/source-attribution";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import type { MatchItemPublic, UserJobStatus } from "@/lib/api-client";
import { classifyMatchReason } from "@/lib/i18n/match-reasons";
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
  variant?: "default" | "schedule";
  onSelect?: (jobId: string) => void;
  onStatusChange: (jobId: string, nextStatus: UserJobStatus) => void;
}

export function OpportunityCard({
  item,
  selected = false,
  busyStatus = false,
  variant = "default",
  onSelect,
  onStatusChange,
}: OpportunityCardProps) {
  const t = useTranslations("matches");
  const tDash = useTranslations("dashboard");
  const tCommon = useTranslations("common");
  const locale = useLocale();
  const { job } = item;
  const deadline = formatDeadlineInfo(job.deadline, job.deadline_source, undefined, locale);
  const priorityMeta = formatPriorityMeta(item.priority, job.deadline, job.deadline_source);
  const priorityLabel = t(priorityMeta.key);
  const applyHref = getSafeExternalUrl(job.apply_url);
  const compText = formatCompensation(job, locale, {
    unstated: t("compensationUnstated"),
    estSuffix: t("estSuffix"),
    perMonth: t("perMonthSuffix"),
    perYear: t("perYearSuffix"),
    lpaSuffix: t("lpaSuffix"),
  });
  const locationText = formatLocationLabel(job, {
    remoteSuffix: t("remoteSuffix"),
    remoteIndia: t("remoteIndia"),
    defaultCountry: t("indiaDefault"),
  });

  const formatReason = (raw: string): string => {
    const classified = classifyMatchReason(raw);
    return classified.kind === "deterministic"
      ? t(classified.key, classified.params)
      : classified.text;
  };

  const isSaved = item.user_status === "saved";
  const isApplied = item.user_status === "applied";

  const visibleMatched = (item.matched_skills ?? []).slice(0, 3);
  const visibleMissing = (item.missing_skills ?? []).slice(0, 2);
  const hiddenCount =
    Math.max(0, (item.matched_skills?.length ?? 0) - visibleMatched.length) +
    Math.max(0, (item.missing_skills?.length ?? 0) - visibleMissing.length);

  if (variant === "schedule") {
    return (
      <div
        data-testid={`opportunity-card-${job.id}`}
        style={{ contentVisibility: "auto", containIntrinsicSize: "auto 74px" }}
        className={cn(
          "group flex flex-col gap-2.5 rounded-[14px] px-3.5 py-2.5 transition-colors duration-150 sm:flex-row sm:items-center sm:justify-between",
          selected
            ? "bg-gradient-to-r from-[#b9e3df] via-[#cbece9] to-[#eaf4e6] text-[#102a42] ring-1 ring-[#277ea3]/45 shadow-[0_4px_14px_rgba(24,63,96,0.08)] dark:from-[#1f4d6e] dark:via-[#1b4361] dark:to-[#183F60] dark:text-[#eaf4e6] dark:ring-[#65bed0]/55"
            : "border border-border/75 bg-surface-muted/75 text-text hover:border-[#277ea3]/45 hover:bg-surface-muted",
        )}
      >
        <div className="flex min-w-0 flex-1 items-center gap-3">
          {/* Left Score & Priority Column matching Schedule time column */}
          <div className="w-[62px] shrink-0">
            <div className="tabular-mono text-[14px] font-bold leading-tight">
              {Math.round(item.final_score)}%
            </div>
            <div
              className={cn(
                "truncate text-[11px] font-medium",
                selected ? "text-[#183F60]/85 dark:text-[#b9e3df]" : "text-text-muted",
              )}
            >
              {priorityLabel}
            </div>
          </div>

          {/* Vertical Accent Strip matching Reference Schedule bar */}
          <div
            aria-hidden="true"
            className={cn(
              "h-8 w-[3px] shrink-0 rounded-full",
              selected ? "bg-[#183F60] dark:bg-[#65bed0]" : "bg-[#65bed0]/45 dark:bg-[#277ea3]/60",
            )}
          />

          {/* Role Title + Company + Location + Attribution */}
          <div className="min-w-0 flex-1">
            <h3 lang="en" className="truncate text-[13.5px] font-semibold leading-snug">
              {onSelect ? (
                <button
                  type="button"
                  onClick={() => onSelect(job.id)}
                  className="hidden w-full truncate text-left hover:underline cursor-pointer lg:block"
                >
                  {job.title}
                </button>
              ) : null}
              <Link
                href={`/jobs/${job.id}`}
                className={cn("block truncate hover:underline", onSelect ? "lg:hidden" : "")}
              >
                {job.title}
              </Link>
            </h3>
            <div
              className={cn(
                "mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11.5px]",
                selected ? "text-[#183F60]/85 dark:text-[#b9e3df]" : "text-text-muted",
              )}
            >
              <span lang="en" className="truncate font-medium">{job.company}</span>
              <span aria-hidden="true">·</span>
              <span className="truncate">{locationText}</span>
              <span aria-hidden="true">·</span>
              <span className="tabular-mono shrink-0">{compText}</span>
              <SourceAttribution
                job={job}
                parens
                className={cn(
                  "shrink-0 text-[11px]",
                  selected ? "text-[#183F60]/75 dark:text-[#b9e3df]/85" : "text-text-muted",
                )}
              />
            </div>
          </div>
        </div>

        {/* Right Controls & Status Pills */}
        <div className="flex flex-wrap items-center justify-end gap-1.5 shrink-0">
          {item.llm_reranked ? (
            <span
              className={cn(
                "inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-medium",
                selected
                  ? "bg-[#ffffff]/90 text-[#183F60] dark:bg-[#0b1c2c]/65 dark:text-[#eaf4e6]"
                  : "border border-border/80 bg-surface text-text-muted",
              )}
            >
              <Sparkles className="h-3 w-3 text-[#277ea3] dark:text-[#65bed0]" strokeWidth={1.75} aria-hidden="true" />
              <span>{tDash("aiReviewed")}</span>
            </span>
          ) : (
            <span
              className={cn(
                "inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-medium",
                selected
                  ? "bg-[#ffffff]/90 text-[#183F60] dark:bg-[#0b1c2c]/65 dark:text-[#eaf4e6]"
                  : "border border-border/80 bg-surface text-text-muted",
              )}
            >
              {item.semantic_score === null ? t("skillOnlyLabel") : t("scoreMatch")}
            </span>
          )}

          <button
            type="button"
            disabled={busyStatus}
            aria-pressed={isSaved}
            aria-label={isSaved ? t("savedJobAria", { title: job.title }) : t("saveJobAria", { title: job.title })}
            onClick={() => onStatusChange(job.id, isSaved ? "new" : "saved")}
            className={cn(
              "inline-flex h-8 w-8 items-center justify-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
              selected
                ? isSaved
                  ? "bg-[#183F60] text-[#eaf4e6] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
                  : "bg-[#ffffff]/85 text-[#183F60] hover:bg-[#ffffff] dark:bg-[#0b1c2c]/65 dark:text-[#eaf4e6]"
                : isSaved
                  ? "bg-accent text-accent-fg"
                  : "border border-border/80 bg-surface text-text-muted hover:text-text",
            )}
          >
            {isSaved ? (
              <BookmarkCheck className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
            ) : (
              <Bookmark className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
            )}
          </button>

          {applyHref ? (
            <a
              href={applyHref}
              target="_blank"
              rel="noopener noreferrer"
              aria-label={t("applyJobAria", { title: job.title })}
              className={cn(
                "inline-flex h-8 items-center gap-1 rounded-full px-2.5 text-[11px] font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                selected
                  ? "bg-[#183F60] text-[#eaf4e6] hover:bg-[#277ea3] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
                  : "border border-border/80 bg-surface text-text hover:bg-surface-muted",
              )}
            >
              <span>{tCommon("apply")}</span>
              <ExternalLink className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
            </a>
          ) : null}

          <button
            type="button"
            disabled={busyStatus}
            aria-label={t("dismissJobAria", { title: job.title })}
            onClick={() => onStatusChange(job.id, "dismissed")}
            className={cn(
              "inline-flex h-8 w-8 items-center justify-center rounded-full transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
              selected
                ? "bg-[#ffffff]/75 text-[#183F60] hover:bg-[#ffffff] dark:bg-[#0b1c2c]/55 dark:text-[#eaf4e6]"
                : "text-text-muted hover:bg-surface hover:text-text",
            )}
          >
            <X className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
          </button>
        </div>
      </div>
    );
  }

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
                  <span>{priorityLabel}</span>
                </Badge>

                <Badge variant="neutral">
                  {job.opportunity_type === "internship" ? (
                    <GraduationCap className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  ) : (
                    <Briefcase className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                  )}
                  <span>{job.opportunity_type === "internship" ? t("typeInternship") : t("typeEntryRole")}</span>
                </Badge>

                {item.llm_reranked ? (
                  <Badge variant="accent">
                    <Sparkles className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
                    <span>{tDash("aiReviewed")}</span>
                  </Badge>
                ) : (
                  <Badge variant="neutral">
                    <span>{t("scoreMatch")}</span>
                  </Badge>
                )}
              </div>

              <h3 lang="en" className="mt-2 min-w-0 text-[18px] font-semibold leading-[1.35] tracking-[-0.01em] text-text">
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
                <span lang="en" className="max-w-full truncate font-medium text-text">{job.company}</span>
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
            {formatReason(item.reasons[0]!)}
            {item.reasons[1] ? ` ${formatReason(item.reasons[1]!)}` : ""}
          </p>
        ) : null}

        {/* Red flag callout if any */}
        {item.red_flags && item.red_flags.length > 0 ? (
          <div className="flex items-start gap-2 rounded-[8px] border border-warning/25 bg-warning-soft px-3 py-2 text-[12px] text-warning-text">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
            <span className="line-clamp-2">{formatReason(item.red_flags[0]!)}</span>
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
                {t("moreSkills", { count: hiddenCount })}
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
              <span>{isSaved ? t("savedState") : t("saveAction")}</span>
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
              <span>{isApplied ? t("appliedState") : t("markApplied")}</span>
            </Button>

            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={busyStatus}
              aria-label={t("dismissJobAria", { title: job.title })}
              onClick={() => onStatusChange(job.id, "dismissed")}
              className="min-h-[44px] sm:min-h-[36px]"
            >
              <X className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
              <span className="sr-only sm:not-sr-only">{t("dismissAction")}</span>
            </Button>

            {applyHref ? (
              <Button asChild variant="outline" size="sm" className="min-h-[44px] sm:min-h-[36px]">
                <a href={applyHref} target="_blank" rel="noopener noreferrer">
                  <span>{tCommon("apply")}</span>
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
