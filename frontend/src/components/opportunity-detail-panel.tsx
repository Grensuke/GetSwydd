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
  Volume2,
  X,
} from "lucide-react";
import Link from "next/link";
import { type ReactNode, useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { CompanyAvatar } from "@/components/company-avatar";
import { DeadlineBadge } from "@/components/deadline-badge";
import { FitRing } from "@/components/fit-ring";
import { SkillChip } from "@/components/skill-chip";
import { SourceAttribution } from "@/components/source-attribution";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { triggerAlertCue } from "@/lib/alert-cues";
import type { MatchDetailPublic, UserJobStatus } from "@/lib/api-client";
import { classifyMatchReason } from "@/lib/i18n/match-reasons";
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
  const t = useTranslations("matches");
  const tCommon = useTranslations("common");
  const tCues = useTranslations("cues");
  const locale = useLocale();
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
          {t("selectOpeningHint")}
        </CardContent>
      </DetailCard>
    );
  }

  const { job, match, description_text, eligibility_json, user_status } = detail;
  const deadline = formatDeadlineInfo(job.deadline, job.deadline_source, undefined, locale);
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

  const hasUrgentDeadline =
    deadline.daysRemaining !== null && deadline.daysRemaining !== undefined && deadline.daysRemaining <= 7;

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
                    <Badge variant={priorityMeta.variant}>{t(priorityMeta.key)}</Badge>
                  ) : null}
                  <Badge variant="neutral">
                    {job.opportunity_type === "internship" ? (
                      <GraduationCap className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                    ) : (
                      <Briefcase className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                    )}
                    <span>{job.opportunity_type === "internship" ? t("typeInternship") : t("typeEntryRole")}</span>
                  </Badge>
                  {!job.is_active ? <Badge variant="warning">{tCommon("statusClosed")}</Badge> : null}
                </div>

                <h2
                  lang="en"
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
                  <span lang="en" className={cn("font-medium", glass ? "text-white" : "text-text")}>
                    {job.company}
                  </span>
                  <SourceAttribution job={job} />
                  <span aria-hidden="true">·</span>
                  <span className="inline-flex items-center gap-1">
                    <MapPin className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                    <span>
                      {formatLocationLabel(job, {
                        remoteSuffix: t("remoteSuffix"),
                        remoteIndia: t("remoteIndia"),
                        defaultCountry: t("indiaDefault"),
                      })}
                    </span>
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

          {/* Key facts strip + Listen button on deadline banner */}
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
            {hasUrgentDeadline ? (
              <button
                type="button"
                onClick={() => {
                  const when =
                    deadline.daysRemaining !== null && deadline.daysRemaining <= 0
                      ? t("deadlineClosesToday")
                      : deadline.daysRemaining === 1
                        ? t("deadlineClosesTomorrow")
                        : t("deadlineClosesInDays", { days: deadline.daysRemaining! });
                  triggerAlertCue({
                    type: "deadline",
                    text: tCues("deadlineCueTemplate", {
                      role: job.title,
                      company: job.company,
                      when,
                    }),
                    locale,
                    userInitiated: true,
                    speak: true,
                  });
                }}
                className={cn(
                  "inline-flex min-h-[36px] items-center gap-1.5 rounded-full border px-2.5 text-[12px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                  glass
                    ? "border-white/25 bg-white/15 text-white hover:bg-white/25"
                    : "border-border bg-surface text-text hover:bg-surface-muted",
                )}
              >
                <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{tCues("listenButton")}</span>
              </button>
            ) : null}
            <span className={cn("tabular-mono font-medium", glass ? "text-white" : "text-text")}>
              {formatCompensation(job, locale, {
                unstated: t("compensationUnstated"),
                estSuffix: t("estSuffix"),
                perMonth: t("perMonthSuffix"),
                perYear: t("perYearSuffix"),
                lpaSuffix: t("lpaSuffix"),
              })}
            </span>
            {minExp !== null ? (
              <span
                className={cn(
                  "tabular-mono text-[12px]",
                  glass ? "text-white/80" : "text-text-muted",
                )}
              >
                {t("expLabel", {
                  range:
                    maxExp !== null && maxExp > minExp
                      ? t("expRange", { min: minExp, max: maxExp })
                      : minExp === 0
                        ? t("expFresher")
                        : t("expPlus", { min: minExp }),
                })}
              </span>
            ) : null}
            {minGrad !== null || maxGrad !== null ? (
              <span
                className={cn(
                  "tabular-mono text-[12px]",
                  glass ? "text-white/80" : "text-text-muted",
                )}
              >
                {t("batchLabel", {
                  range:
                    minGrad && maxGrad && minGrad !== maxGrad
                      ? `${minGrad}–${maxGrad}`
                      : String(maxGrad ?? minGrad),
                })}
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
                  className="glass-btn glass-btn-primary min-h-[44px]"
                >
                  <span>{t("applyOnSite")}</span>
                  <ExternalLink className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                </a>
              ) : (
                <Button asChild variant="primary" className="min-h-[44px]">
                  <a href={applyHref} target="_blank" rel="noopener noreferrer">
                    <span>{t("applyOnSite")}</span>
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
                {t("noApplyLink")}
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
                    "glass-btn min-h-[44px]",
                    isSaved && "glass-btn-primary",
                  )}
                >
                  {isSaved ? (
                    <BookmarkCheck className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  ) : (
                    <Bookmark className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  )}
                  <span>{isSaved ? t("savedState") : t("saveAction")}</span>
                </button>

                <button
                  type="button"
                  disabled={busyStatus}
                  aria-pressed={isApplied}
                  onClick={() => onStatusChange(job.id, isApplied ? "saved" : "applied")}
                  className={cn(
                    "glass-btn min-h-[44px]",
                    isApplied && "glass-btn-primary",
                  )}
                >
                  <CheckCheck className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  <span>{isApplied ? t("appliedState") : t("markApplied")}</span>
                </button>

                <button
                  type="button"
                  disabled={busyStatus}
                  onClick={() =>
                    onStatusChange(job.id, user_status === "dismissed" ? "new" : "dismissed")
                  }
                  className="glass-btn min-h-[44px]"
                >
                  <X className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  <span>{user_status === "dismissed" ? t("undoDismiss") : t("dismissAction")}</span>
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
                  <span>{isSaved ? t("savedState") : t("saveAction")}</span>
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
                  <span>{isApplied ? t("appliedState") : t("markApplied")}</span>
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
                  <span>{user_status === "dismissed" ? t("undoDismiss") : t("dismissAction")}</span>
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
                    <span>{t("confirmDelete")}</span>
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    disabled={busyStatus}
                    onClick={() => setConfirmingDelete(false)}
                    className="min-h-[44px]"
                  >
                    {tCommon("cancel")}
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
                  <span>{t("deleteOpening")}</span>
                </Button>
              )
            ) : null}

            {showOpenFullLink ? (
              glass ? (
                <Link href={`/jobs/${job.id}`} className="glass-btn ml-auto min-h-[44px]">
                  <span>{t("fullPageLink")}</span>
                  <ArrowUpRight className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                </Link>
              ) : (
                <Button asChild variant="ghost" className="ml-auto min-h-[44px]">
                  <Link href={`/jobs/${job.id}`}>
                    <span>{t("fullPageLink")}</span>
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
              <span>{t("whyRankedTitle")}</span>
              <Badge variant={match.llm_reranked ? "accent" : "neutral"}>
                {match.llm_reranked ? (
                  <>
                    <Sparkles className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                    <span>{t("tier1Badge")}</span>
                  </>
                ) : (
                  <span>{t("tier2Badge")}</span>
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
                  {t("scoreSkillOverlap")}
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
                  {t("scoreSemanticFit")}
                </div>
                <div
                  className={cn(
                    "tabular-mono mt-1 text-[20px] font-semibold",
                    glass ? "text-white" : "text-text",
                  )}
                >
                  {match.semantic_score !== null && match.semantic_score !== undefined
                    ? Math.round(match.semantic_score)
                    : t("skillOnlyLabel")}
                </div>
              </div>
              <div
                className={cn(
                  "flex flex-col justify-between rounded-[12px] border p-3",
                  glass ? "border-white/20 bg-white/10" : "border-border bg-surface-muted",
                )}
              >
                <div className={cn("text-[12px]", glass ? "text-white/80" : "text-text-muted")}>
                  {t("scoreCandidate")}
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
                  {t("scoreAiFit")}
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
                {match.llm_unavailable_reason}. {t("deterministicSignalsNote")}
              </p>
            ) : null}

            {/* Reasons: deterministic patterns localized, LLM text kept English with badge */}
            {match.reasons && match.reasons.length > 0 ? (
              <ul
                className={cn(
                  "space-y-2 text-[14px] leading-[1.5]",
                  glass ? "text-white/95" : "text-text",
                )}
              >
                {match.reasons.map((reason, idx) => {
                  const classified = classifyMatchReason(reason);
                  return (
                    <li key={`${idx}-${reason.slice(0, 16)}`} className="flex items-start gap-2">
                      <CheckCircle2
                        className={cn(
                          "mt-0.5 h-4 w-4 shrink-0",
                          glass ? "text-[#b9e3df]" : "text-success-text",
                        )}
                        strokeWidth={1.75}
                        aria-hidden="true"
                      />
                      {classified.kind === "deterministic" ? (
                        <span>
                          {t(`deterministicReasons.${classified.key}`, classified.params)}
                        </span>
                      ) : (
                        <span className="flex flex-col gap-1">
                          <span lang="en">{classified.text}</span>
                          {locale !== "en" ? (
                            <span className="inline-block w-fit rounded bg-surface-muted/80 px-1.5 py-0.5 text-[11px] font-medium text-text-muted">
                              {tCommon("generatedInEnglish")}
                            </span>
                          ) : null}
                        </span>
                      )}
                    </li>
                  );
                })}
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
                {match.red_flags.map((flag, idx) => {
                  const classified = classifyMatchReason(flag);
                  return (
                    <div key={`${idx}-${flag.slice(0, 16)}`} className="flex items-start gap-2">
                      <AlertTriangle
                        className="mt-0.5 h-4 w-4 shrink-0"
                        strokeWidth={1.75}
                        aria-hidden="true"
                      />
                      <span>
                        {classified.kind === "deterministic"
                          ? t(`deterministicReasons.${classified.key}`, classified.params)
                          : classified.text}
                      </span>
                    </div>
                  );
                })}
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
                    {t("matchedSkillsHeading", { count: match.matched_skills.length })}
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
                    {t("missingSkillsHeading", { count: match.missing_skills.length })}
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

      {/* Full Job Description (sanitized plain text only, stays English) */}
      <DetailCard glass={glass}>
        <CardHeader>
          <CardTitle className={cn("flex flex-wrap items-center justify-between gap-2 text-[18px]", glass && "text-white")}>
            <span>{t("roleDescriptionTitle")}</span>
            {locale !== "en" ? (
              <span className="rounded bg-white/15 px-2 py-0.5 text-[11px] font-medium text-white/90">
                {tCommon("generatedInEnglish")}
              </span>
            ) : null}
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
                {t("extractedSkillsHeading")}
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
            lang="en"
            className={cn(
              "whitespace-pre-wrap break-words text-[14px] leading-[1.6]",
              glass ? "text-white/90" : "text-text-muted",
            )}
          >
            {description_text || t("noDescription")}
          </div>

          <SourceAttribution
            job={job}
            prefix={`${t("listingSourcePrefix")} `}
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
