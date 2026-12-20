"use client";

import {
  AlertTriangle,
  Bookmark,
  BookmarkCheck,
  Briefcase,
  CheckCheck,
  ExternalLink,
  FilePlus2,
  GraduationCap,
  MapPin,
  RotateCcw,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { CompanyAvatar } from "@/components/company-avatar";
import { DeadlineBadge } from "@/components/deadline-badge";
import { EmptyState } from "@/components/empty-state";
import { FitRing } from "@/components/fit-ring";
import { SkillChip } from "@/components/skill-chip";
import { SourceAttribution } from "@/components/source-attribution";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  apiClient,
  extractApiError,
  type SavedJobItemPublic,
  type UserJobStatus,
} from "@/lib/api-client";
import { formatApiError } from "@/lib/i18n/errors";
import { classifyMatchReason } from "@/lib/i18n/match-reasons";
import {
  formatCompensation,
  formatDeadlineInfo,
  formatLocationLabel,
  formatTimestampIst,
  getSafeExternalUrl,
} from "@/lib/job-format";

export interface SavedJobsWorkspaceProps {
  initialItems: SavedJobItemPublic[];
  initialErrorMessage?: string | null;
}

type StatusTab = "all" | "saved" | "applied" | "dismissed";

export function SavedJobsWorkspace({
  initialItems,
  initialErrorMessage = null,
}: SavedJobsWorkspaceProps) {
  const t = useTranslations("saved");
  const tMatches = useTranslations("matches");
  const tCommon = useTranslations("common");
  const tErr = useTranslations("errors");
  const locale = useLocale();
  const [items, setItems] = useState<SavedJobItemPublic[]>(initialItems);
  const [activeTab, setActiveTab] = useState<StatusTab>("all");
  const [busyJobIds, setBusyJobIds] = useState<Record<string, boolean>>({});
  const [errorMessage, setErrorMessage] = useState<string | null>(initialErrorMessage);

  async function reloadSaved() {
    setErrorMessage(null);
    const { data, error, response } = await apiClient.GET("/api/v1/jobs/saved");
    if (error || !response.ok || !data) {
      const parsed = extractApiError(error, response.status);
      setErrorMessage(tErr(formatApiError(parsed.code, response.status)));
      return;
    }
    setItems(data.items);
  }

  async function handleStatusUpdate(jobId: string, nextStatus: UserJobStatus) {
    setBusyJobIds((prev) => ({ ...prev, [jobId]: true }));
    const { data, error, response } = await apiClient.PUT("/api/v1/jobs/{job_id}/status", {
      params: { path: { job_id: jobId } },
      body: { status: nextStatus },
    });
    setBusyJobIds((prev) => ({ ...prev, [jobId]: false }));

    if (error || !response.ok || !data) {
      const parsed = extractApiError(error, response.status);
      toast.error(tErr(formatApiError(parsed.code, response.status)));
      return;
    }

    if (nextStatus === "new") {
      setItems((prev) => prev.filter((item) => item.job.id !== jobId));
      toast.success(t("removedToast"));
      return;
    }

    setItems((prev) =>
      prev.map((item) =>
        item.job.id === jobId
          ? { ...item, user_status: data.status, status_updated_at: data.updated_at }
          : item,
      ),
    );
    toast.success(
      nextStatus === "applied"
        ? tMatches("appliedState")
        : nextStatus === "saved"
          ? t("movedToSavedToast")
          : t("markedDismissedToast"),
    );
  }

  async function handleDeleteCaptured(jobId: string) {
    setBusyJobIds((prev) => ({ ...prev, [jobId]: true }));
    const { error, response } = await apiClient.DELETE("/api/v1/captures/{job_id}", {
      params: { path: { job_id: jobId } },
    });
    setBusyJobIds((prev) => ({ ...prev, [jobId]: false }));

    if (error || !response.ok) {
      const parsed = extractApiError(error, response.status);
      toast.error(tErr(formatApiError(parsed.code, response.status)));
      return;
    }

    setItems((prev) => prev.filter((x) => x.job.id !== jobId));
    toast.success(t("deletedCapturedToast"));
  }

  const counts = useMemo(() => {
    let saved = 0;
    let applied = 0;
    let dismissed = 0;
    for (const item of items) {
      if (item.user_status === "saved") saved += 1;
      else if (item.user_status === "applied") applied += 1;
      else if (item.user_status === "dismissed") dismissed += 1;
    }
    return { all: items.length, saved, applied, dismissed };
  }, [items]);

  const filteredItems = useMemo(() => {
    if (activeTab === "all") {
      return items.filter((i) => i.user_status === "saved" || i.user_status === "applied");
    }
    return items.filter((i) => i.user_status === activeTab);
  }, [items, activeTab]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h1 tabIndex={-1} className="text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px] focus:outline-none">
            {t("pageTitle")}
          </h1>
          <p className="mt-1 text-[16px] text-text-muted">{t("pageSubtitleFull")}</p>
        </div>

        <Button asChild variant="outline" className="min-h-[44px] shrink-0">
          <Link href="/capture">
            <FilePlus2 className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
            <span>{t("addOpening")}</span>
          </Link>
        </Button>
      </div>

      {errorMessage ? (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-[12px] border border-danger/30 bg-danger-soft p-4 text-[14px] text-danger-text"
        >
          <span>{errorMessage}</span>
          <Button type="button" variant="outline" size="sm" onClick={reloadSaved}>
            {t("retryBtn")}
          </Button>
        </div>
      ) : null}

      <Tabs value={activeTab} onValueChange={(v) => setActiveTab(v as StatusTab)}>
        <TabsList className="max-w-full flex-wrap">
          <TabsTrigger value="all">
            {t("tabAll", { count: counts.saved + counts.applied })}
          </TabsTrigger>
          <TabsTrigger value="saved">{t("tabSaved", { count: counts.saved })}</TabsTrigger>
          <TabsTrigger value="applied">{t("tabApplied", { count: counts.applied })}</TabsTrigger>
          <TabsTrigger value="dismissed">{t("tabDismissed", { count: counts.dismissed })}</TabsTrigger>
        </TabsList>

        {(["all", "saved", "applied", "dismissed"] as const).map((tabKey) => (
          <TabsContent key={tabKey} value={tabKey} forceMount={tabKey === activeTab ? true : undefined}>
            {tabKey === activeTab ? (
              filteredItems.length === 0 ? (
                <EmptyState
                  title={
                    activeTab === "applied"
                      ? t("emptyAppliedTitle")
                      : activeTab === "dismissed"
                        ? t("emptyDismissedTitle")
                        : t("emptySavedTitle")
                  }
                  description={t("emptyBodyFull")}
                  action={
                    <Button asChild variant="outline" className="min-h-[44px]">
                      <Link href="/matches">{tCommon("back")}</Link>
                    </Button>
                  }
                />
              ) : (
                <div className="space-y-4">
                  {filteredItems.map((item) => {
                    const { job } = item;
                    const deadline = formatDeadlineInfo(job.deadline, job.deadline_source, undefined, locale);
                    const applyHref = getSafeExternalUrl(job.apply_url);
                    const busy = Boolean(busyJobIds[job.id]);
                    const updatedIst = formatTimestampIst(item.status_updated_at, locale);

                    return (
                      <Card key={job.id} data-testid={`saved-job-card-${job.id}`}>
                        <CardContent className="flex flex-col gap-4">
                          <div className="flex items-start justify-between gap-3">
                            <div className="flex min-w-0 flex-1 items-start gap-3">
                              <CompanyAvatar company={job.company} size="md" />
                              <div className="min-w-0 flex-1">
                                <div className="flex flex-wrap items-center gap-2">
                                  <Badge
                                    variant={
                                      item.user_status === "applied"
                                        ? "success"
                                        : item.user_status === "dismissed"
                                          ? "neutral"
                                          : "accent"
                                    }
                                  >
                                    {item.user_status === "applied" ? (
                                      <CheckCheck className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                                    ) : (
                                      <BookmarkCheck
                                        className="h-3.5 w-3.5"
                                        strokeWidth={1.75}
                                        aria-hidden="true"
                                      />
                                    )}
                                    <span>
                                      {item.user_status === "applied"
                                        ? tMatches("appliedState")
                                        : item.user_status === "dismissed"
                                          ? tMatches("dismissAction")
                                          : tMatches("savedState")}
                                    </span>
                                  </Badge>

                                  <Badge variant="neutral">
                                    {job.opportunity_type === "internship" ? (
                                      <GraduationCap
                                        className="h-3.5 w-3.5"
                                        strokeWidth={1.75}
                                        aria-hidden="true"
                                      />
                                    ) : (
                                      <Briefcase
                                        className="h-3.5 w-3.5"
                                        strokeWidth={1.75}
                                        aria-hidden="true"
                                      />
                                    )}
                                    <span>
                                      {job.opportunity_type === "internship"
                                        ? tMatches("typeInternship")
                                        : tMatches("typeEntryRole")}
                                    </span>
                                  </Badge>

                                  {!job.is_active ? (
                                    <Badge variant="warning">
                                      <AlertTriangle
                                        className="h-3.5 w-3.5"
                                        strokeWidth={1.75}
                                        aria-hidden="true"
                                      />
                                      <span>{tCommon("statusClosed")}</span>
                                    </Badge>
                                  ) : null}
                                </div>

                                <h2 lang="en" className="mt-2 text-[18px] font-semibold leading-[1.35] text-text">
                                  <Link href={`/jobs/${job.id}`} className="line-clamp-2 hover:text-accent">
                                    {job.title}
                                  </Link>
                                </h2>

                                <div className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[14px] text-text-muted">
                                  <span lang="en" className="font-medium text-text">{job.company}</span>
                                  <SourceAttribution job={job} parens className="text-[12px]" />
                                  <span className="inline-flex items-center gap-1">
                                    <MapPin className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                                    <span>
                                      {formatLocationLabel(job, {
                                        remoteSuffix: tMatches("remoteSuffix"),
                                        remoteIndia: tMatches("remoteIndia"),
                                        defaultCountry: tMatches("indiaDefault"),
                                      })}
                                    </span>
                                  </span>
                                  {updatedIst ? (
                                    <span className="text-[12px]">
                                      {t("updatedIst", { stamp: updatedIst })}
                                    </span>
                                  ) : null}
                                </div>
                              </div>
                            </div>

                            {item.match_score !== null && item.match_score !== undefined ? (
                              <FitRing score={item.match_score} size="sm" className="shrink-0" />
                            ) : null}
                          </div>

                          {item.filter_rejection_message ? (
                            <div
                              data-testid={`saved-filter-reason-${job.id}`}
                              className="flex flex-wrap items-center gap-2"
                            >
                              <Badge
                                variant="warning"
                                className="max-w-full whitespace-normal py-1 text-left"
                              >
                                <span>{item.filter_rejection_message}</span>
                              </Badge>
                              {item.filter_rejection_action === "profile" ? (
                                <Link
                                  href="/profile"
                                  className="text-[12px] font-medium text-accent hover:underline"
                                >
                                  {t("confirmProfileLink")}
                                </Link>
                              ) : item.filter_rejection_action === "none" ? null : (
                                <Link
                                  href="/settings"
                                  className="text-[12px] font-medium text-accent hover:underline"
                                >
                                  {t("updatePrefsLink")}
                                </Link>
                              )}
                            </div>
                          ) : null}

                          {item.reasons && item.reasons.length > 0 ? (
                            <p className="line-clamp-2 text-[14px] text-text-muted">
                              {(() => {
                                const c = classifyMatchReason(item.reasons[0]!);
                                return c.kind === "deterministic"
                                  ? tMatches(`deterministicReasons.${c.key}`, c.params)
                                  : c.text;
                              })()}
                            </p>
                          ) : null}

                          {(item.matched_skills?.length ?? 0) > 0 ||
                          (item.missing_skills?.length ?? 0) > 0 ? (
                            <div className="flex flex-wrap gap-1.5">
                              {(item.matched_skills ?? []).slice(0, 3).map((s) => (
                                <SkillChip key={`sm-${s}`} name={s} variant="matched" />
                              ))}
                              {(item.missing_skills ?? []).slice(0, 2).map((s) => (
                                <SkillChip key={`sx-${s}`} name={s} variant="missing" />
                              ))}
                            </div>
                          ) : null}

                          <div className="flex flex-col gap-3 border-t border-border pt-3 sm:flex-row sm:items-center sm:justify-between">
                            <div className="flex flex-wrap items-center gap-2">
                              <DeadlineBadge
                                daysRemaining={deadline.daysRemaining}
                                confidence={deadline.confidence}
                                formattedDate={deadline.formattedDate}
                              />
                              <span className="tabular-mono text-[12px] font-medium text-text-muted">
                                {formatCompensation(job, locale, {
                                  unstated: tMatches("compensationUnstated"),
                                  estSuffix: tMatches("estSuffix"),
                                  perMonth: tMatches("perMonthSuffix"),
                                  perYear: tMatches("perYearSuffix"),
                                  lpaSuffix: tMatches("lpaSuffix"),
                                })}
                              </span>
                            </div>

                            <div className="flex flex-wrap items-center gap-2">
                              {item.user_status !== "applied" ? (
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  disabled={busy}
                                  onClick={() => handleStatusUpdate(job.id, "applied")}
                                  className="min-h-[44px] sm:min-h-[36px]"
                                >
                                  <CheckCheck className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                                  <span>{tMatches("markApplied")}</span>
                                </Button>
                              ) : (
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  disabled={busy}
                                  onClick={() => handleStatusUpdate(job.id, "saved")}
                                  className="min-h-[44px] sm:min-h-[36px]"
                                >
                                  <Bookmark className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                                  <span>{t("moveToSavedBtn")}</span>
                                </Button>
                              )}

                              {item.user_status === "dismissed" ? (
                                <Button
                                  type="button"
                                  variant="outline"
                                  size="sm"
                                  disabled={busy}
                                  onClick={() => handleStatusUpdate(job.id, "saved")}
                                  className="min-h-[44px] sm:min-h-[36px]"
                                >
                                  <RotateCcw className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                                  <span>{t("restoreBtn")}</span>
                                </Button>
                              ) : (
                                <Button
                                  type="button"
                                  variant="ghost"
                                  size="sm"
                                  disabled={busy}
                                  onClick={() => handleStatusUpdate(job.id, "new")}
                                  className="min-h-[44px] sm:min-h-[36px]"
                                >
                                  <span>{t("removeBtn")}</span>
                                </Button>
                              )}

                              {applyHref && job.is_active ? (
                                <Button
                                  asChild
                                  variant="outline"
                                  size="sm"
                                  className="min-h-[44px] sm:min-h-[36px]"
                                >
                                  <a href={applyHref} target="_blank" rel="noopener noreferrer">
                                    <span>{tCommon("apply")}</span>
                                    <ExternalLink
                                      className="h-3.5 w-3.5"
                                      strokeWidth={1.75}
                                      aria-hidden="true"
                                    />
                                  </a>
                                </Button>
                              ) : null}

                              {job.visibility === "private" && job.origin === "user_capture" ? (
                                <Button
                                  type="button"
                                  variant="ghost"
                                  size="sm"
                                  disabled={busy}
                                  aria-label={t("deleteAria", { title: job.title })}
                                  onClick={() => void handleDeleteCaptured(job.id)}
                                  className="min-h-[44px] text-danger-text hover:bg-danger-soft sm:min-h-[36px]"
                                >
                                  <Trash2 className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                                  <span>{t("deleteBtn")}</span>
                                </Button>
                              ) : null}
                            </div>
                          </div>
                        </CardContent>
                      </Card>
                    );
                  })}
                </div>
              )
            ) : null}
          </TabsContent>
        ))}
      </Tabs>
    </div>
  );
}
