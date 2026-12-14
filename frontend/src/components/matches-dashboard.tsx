"use client";

import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  FilePlus2,
  FileText,
  Filter,
  Loader2,
  RefreshCw,
  SlidersHorizontal,
  Sparkles,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { EmptyState } from "@/components/empty-state";
import { OpportunityCard } from "@/components/opportunity-card";
import { OpportunityDetailPanel } from "@/components/opportunity-detail-panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  apiClient,
  extractApiError,
  type ApplyPriority,
  type MatchDetailPublic,
  type MatchListResponse,
  type MatchRunPublic,
  type UserJobStatus,
} from "@/lib/api-client";
import { formatTimestampIst } from "@/lib/job-format";

export interface MatchesDashboardProps {
  firstName: string;
  emailVerified: boolean;
  hasConfirmedProfile: boolean;
  hasDraftProfile: boolean;
  activeResumeFilename: string | null;
  initialMatches: MatchListResponse | null;
  initialErrorMessage?: string | null;
}

const TERMINAL_RUN_STATUSES = new Set<MatchRunPublic["status"]>([
  "success",
  "partial_success",
  "failed",
  "skipped_locked",
]);

export function MatchesDashboard({
  firstName,
  emailVerified,
  hasConfirmedProfile,
  hasDraftProfile,
  activeResumeFilename,
  initialMatches,
  initialErrorMessage = null,
}: MatchesDashboardProps) {
  const [feed, setFeed] = useState<MatchListResponse | null>(initialMatches);
  const [loadingFeed, setLoadingFeed] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [feedError, setFeedError] = useState<string | null>(initialErrorMessage);

  const [opportunityFilter, setOpportunityFilter] = useState<"all" | "internship" | "job">("all");
  const [priorityFilter, setPriorityFilter] = useState<"all" | ApplyPriority>("all");
  const [minScoreFilter, setMinScoreFilter] = useState<number | null>(null);

  const [selectedJobId, setSelectedJobId] = useState<string | null>(
    () => initialMatches?.items[0]?.job_id ?? null,
  );
  const [detailByJobId, setDetailByJobId] = useState<Record<string, MatchDetailPublic>>({});
  const [detailLoadingId, setDetailLoadingId] = useState<string | null>(null);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [busyJobIds, setBusyJobIds] = useState<Record<string, boolean>>({});
  const [refreshRun, setRefreshRun] = useState<MatchRunPublic | null>(
    () => initialMatches?.latest_run ?? null,
  );
  const [isRefreshing, setIsRefreshing] = useState<boolean>(() => {
    const status = initialMatches?.latest_run?.status;
    return status === "queued" || status === "running";
  });

  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const isMountedRef = useRef(true);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      if (pollTimerRef.current) {
        clearTimeout(pollTimerRef.current);
      }
    };
  }, []);

  const fetchMatches = useCallback(
    async (opts?: {
      offset?: number;
      append?: boolean;
      opp?: "all" | "internship" | "job";
      pri?: "all" | ApplyPriority;
      minScore?: number | null;
    }) => {
      const opp = opts?.opp ?? opportunityFilter;
      const pri = opts?.pri ?? priorityFilter;
      const minScore = opts?.minScore !== undefined ? opts.minScore : minScoreFilter;
      const offset = opts?.offset ?? 0;

      if (opts?.append) {
        setLoadingMore(true);
      } else {
        setLoadingFeed(true);
        setFeedError(null);
      }

      const { data, error, response } = await apiClient.GET("/api/v1/matches", {
        params: {
          query: {
            limit: 20,
            offset,
            ...(opp !== "all" ? { opportunity_type: opp } : {}),
            ...(pri !== "all" ? { priority: pri } : {}),
            ...(minScore !== null ? { min_score: minScore } : {}),
          },
        },
      });

      if (!isMountedRef.current) return;

      if (opts?.append) {
        setLoadingMore(false);
      } else {
        setLoadingFeed(false);
      }

      if (error || !response.ok || !data) {
        const parsed = extractApiError(error, response.status);
        setFeedError(parsed.message);
        return;
      }

      setFeed((prev) => {
        if (opts?.append && prev) {
          const existingIds = new Set(prev.items.map((x) => x.job_id));
          const appended = data.items.filter((x) => !existingIds.has(x.job_id));
          return {
            ...data,
            items: [...prev.items, ...appended],
          };
        }
        return data;
      });
      if (data.latest_run) {
        setRefreshRun(data.latest_run);
      }
      if (!opts?.append) {
        setSelectedJobId((prevSel) => {
          if (prevSel && data.items.some((x) => x.job_id === prevSel)) {
            return prevSel;
          }
          return data.items[0]?.job_id ?? null;
        });
      }
    },
    [opportunityFilter, priorityFilter, minScoreFilter],
  );

  // Load full detail for currently selected desktop pane item
  useEffect(() => {
    if (!selectedJobId || detailByJobId[selectedJobId]) {
      return;
    }
    let cancelled = false;

    async function loadDetail(jobId: string) {
      await Promise.resolve();
      if (cancelled || !isMountedRef.current) return;
      setDetailLoadingId(jobId);
      setDetailError(null);
      try {
        const { data, error, response } = await apiClient.GET("/api/v1/jobs/{job_id}", {
          params: { path: { job_id: jobId } },
        });
        if (cancelled || !isMountedRef.current) return;
        setDetailLoadingId(null);
        if (error || !response.ok || !data) {
          setDetailError(extractApiError(error, response.status).message);
          return;
        }
        setDetailByJobId((prev) => ({ ...prev, [jobId]: data }));
      } catch {
        if (cancelled || !isMountedRef.current) return;
        setDetailLoadingId(null);
        setDetailError("Could not load job details right now. Try selecting it again.");
      }
    }

    void loadDetail(selectedJobId);
    return () => {
      cancelled = true;
    };
  }, [selectedJobId, detailByJobId]);

  const waitAndPollRun = useCallback(
    async (runId: string) => {
      while (isMountedRef.current) {
        const { data, error, response } = await apiClient.GET("/api/v1/matches/refresh/{run_id}", {
          params: { path: { run_id: runId } },
        });
        if (!isMountedRef.current) return;

        if (error || !response.ok || !data) {
          setIsRefreshing(false);
          toast.error("Unable to check match refresh status. Please reload in a moment.", {
            id: "match-refresh",
          });
          return;
        }

        setRefreshRun(data);
        if (TERMINAL_RUN_STATUSES.has(data.status)) {
          setIsRefreshing(false);
          setDetailByJobId({});
          await fetchMatches({ offset: 0 });
          if (data.status === "failed") {
            toast.error(data.error_message || "Match refresh failed. Existing matches were kept.", {
              id: "match-refresh",
            });
          } else if (data.status === "skipped_locked") {
            toast.success("A match refresh is already running in the background.", {
              id: "match-refresh",
            });
          } else {
            toast.success(
              data.llm_unavailable_reason
                ? `Updated ${data.passed_filter} matches (${data.llm_unavailable_reason}).`
                : `Refreshed ${data.passed_filter} matching openings.`,
              { id: "match-refresh" },
            );
          }
          return;
        }

        await new Promise<void>((resolve) => {
          pollTimerRef.current = setTimeout(resolve, 1200);
        });
      }
    },
    [fetchMatches],
  );

  // Resume polling if initial SSR state loaded while a run was already in flight
  useEffect(() => {
    const status = refreshRun?.status;
    if ((status === "queued" || status === "running") && refreshRun?.id && !pollTimerRef.current) {
      pollTimerRef.current = setTimeout(() => {
        void waitAndPollRun(refreshRun.id);
      }, 1200);
    }
  }, [refreshRun, waitAndPollRun]);

  async function handleStartRefresh() {
    if (isRefreshing) return;
    setIsRefreshing(true);
    const { data, error, response } = await apiClient.POST("/api/v1/matches/refresh");
    if (!isMountedRef.current) return;

    if (error || !response.ok || !data) {
      setIsRefreshing(false);
      toast.error(extractApiError(error, response.status).message, { id: "match-refresh" });
      return;
    }

    toast.loading("Refreshing your matches in the background...", { id: "match-refresh" });
    await waitAndPollRun(data.run_id);
  }

  async function handleStatusChange(jobId: string, nextStatus: UserJobStatus) {
    setBusyJobIds((prev) => ({ ...prev, [jobId]: true }));
    const { data, error, response } = await apiClient.PUT("/api/v1/jobs/{job_id}/status", {
      params: { path: { job_id: jobId } },
      body: { status: nextStatus },
    });
    if (!isMountedRef.current) return;
    setBusyJobIds((prev) => ({ ...prev, [jobId]: false }));

    if (error || !response.ok || !data) {
      toast.error(extractApiError(error, response.status).message);
      return;
    }

    if (nextStatus === "dismissed") {
      setFeed((prev) => {
        if (!prev) return prev;
        const remaining = prev.items.filter((x) => x.job_id !== jobId);
        if (selectedJobId === jobId) {
          setSelectedJobId(remaining[0]?.job_id ?? null);
        }
        return {
          ...prev,
          items: remaining,
          total: Math.max(0, prev.total - 1),
        };
      });
      toast.success("Opening dismissed from your feed.");
      return;
    }

    setFeed((prev) =>
      prev
        ? {
            ...prev,
            items: prev.items.map((x) =>
              x.job_id === jobId ? { ...x, user_status: data.status } : x,
            ),
          }
        : prev,
    );
    setDetailByJobId((prev) => {
      const existing = prev[jobId];
      if (!existing) return prev;
      return {
        ...prev,
        [jobId]: {
          ...existing,
          user_status: data.status,
          match: existing.match ? { ...existing.match, user_status: data.status } : null,
        },
      };
    });

    if (nextStatus === "saved") toast.success("Saved to your tracker.");
    else if (nextStatus === "applied") toast.success("Marked as applied.");
    else toast.success("Removed from saved list.");
  }

  async function handleDeleteCaptured(jobId: string) {
    setBusyJobIds((prev) => ({ ...prev, [jobId]: true }));
    const { error, response } = await apiClient.DELETE("/api/v1/captures/{job_id}", {
      params: { path: { job_id: jobId } },
    });
    if (!isMountedRef.current) return;
    setBusyJobIds((prev) => ({ ...prev, [jobId]: false }));

    if (error || !response.ok) {
      toast.error(extractApiError(error, response.status).message);
      return;
    }

    setFeed((prev) => {
      if (!prev) return prev;
      const remaining = prev.items.filter((x) => x.job_id !== jobId);
      if (selectedJobId === jobId) {
        setSelectedJobId(remaining[0]?.job_id ?? null);
      }
      return {
        ...prev,
        items: remaining,
        total: Math.max(0, prev.total - 1),
      };
    });
    setDetailByJobId((prev) => {
      const next = { ...prev };
      delete next[jobId];
      return next;
    });
    toast.success("Captured opening deleted.");
  }

  function applyFilterUpdate(next: {
    opp?: "all" | "internship" | "job";
    pri?: "all" | ApplyPriority;
    minScore?: number | null;
  }) {
    const opp = next.opp ?? opportunityFilter;
    const pri = next.pri ?? priorityFilter;
    const minScore = next.minScore !== undefined ? next.minScore : minScoreFilter;
    setOpportunityFilter(opp);
    setPriorityFilter(pri);
    setMinScoreFilter(minScore);
    void fetchMatches({ offset: 0, opp, pri, minScore });
  }

  const items = useMemo(() => feed?.items ?? [], [feed]);
  const tier1Items = useMemo(() => items.filter((x) => x.llm_reranked), [items]);
  const tier2Items = useMemo(() => items.filter((x) => !x.llm_reranked), [items]);

  const hasActiveFilters =
    opportunityFilter !== "all" || priorityFilter !== "all" || minScoreFilter !== null;
  const topSpotlight = !hasActiveFilters ? tier1Items.slice(0, 3) : [];

  const selectedItem = items.find((x) => x.job_id === selectedJobId) ?? items[0] ?? null;
  const activeDetail: MatchDetailPublic | null = useMemo(() => {
    if (!selectedItem) return null;
    if (detailByJobId[selectedItem.job_id]) {
      return detailByJobId[selectedItem.job_id]!;
    }
    return {
      job: selectedItem.job,
      description_text: "",
      eligibility_json: {},
      user_status: selectedItem.user_status,
      match: selectedItem,
    };
  }, [selectedItem, detailByJobId]);

  const lastRunStamp = formatTimestampIst(refreshRun?.finished_at ?? refreshRun?.started_at);

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="accent">Daily shortlist</Badge>
            {feed?.scoring_mode === "skill_only" ? (
              <Badge variant="neutral">Skill-only scoring</Badge>
            ) : null}
            {!emailVerified ? <Badge variant="warning">Verify email for alerts</Badge> : null}
          </div>
          <h1 className="mt-2 text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px]">
            Welcome back, {firstName}
          </h1>
          <p className="mt-1 text-[16px] text-text-muted">
            {hasConfirmedProfile
              ? "Prioritized internships and entry-level roles tailored to your confirmed profile."
              : hasDraftProfile
                ? "Your parsed profile draft is waiting for confirmation before matching starts."
                : "Upload your resume and confirm your profile to generate ranked daily matches."}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <Button asChild variant="outline" className="min-h-[44px]">
            <Link href="/capture">
              <FilePlus2 className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
              <span>Add opening</span>
            </Link>
          </Button>
          {hasConfirmedProfile ? (
            <Button
              type="button"
              variant="primary"
              disabled={isRefreshing}
              onClick={handleStartRefresh}
              className="min-h-[44px]"
            >
              {isRefreshing ? (
                <Loader2 className="h-4 w-4 animate-spin" strokeWidth={1.75} aria-hidden="true" />
              ) : (
                <RefreshCw className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
              )}
              <span>{isRefreshing ? "Refreshing matches..." : "Refresh matches"}</span>
            </Button>
          ) : (
            <Button asChild variant="primary" className="min-h-[44px]">
              <Link href={hasDraftProfile ? "/profile" : "/onboarding"}>
                <span>{hasDraftProfile ? "Review & confirm profile" : "Upload resume"}</span>
                <ArrowRight className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
              </Link>
            </Button>
          )}
        </div>
      </div>

      {/* Onboarding / Unconfirmed Profile Banner */}
      {!hasConfirmedProfile ? (
        <div className="grid gap-4 md:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-[18px]">
                <FileText className="h-5 w-5 text-accent" strokeWidth={1.75} aria-hidden="true" />
                <span>{hasDraftProfile ? "Confirm your skills & preferences" : "Next step: Resume upload"}</span>
              </CardTitle>
              <CardDescription>
                {activeResumeFilename
                  ? `Active file: ${activeResumeFilename}`
                  : "Upload a PDF or Word (.docx) resume under 5 MB."}
              </CardDescription>
            </CardHeader>
            <CardContent>
              <ul className="space-y-2 text-[14px] text-text-muted">
                <li className="flex items-center gap-2">
                  <CheckCircle2
                    className="h-4 w-4 shrink-0 text-success-text"
                    strokeWidth={1.75}
                    aria-hidden="true"
                  />
                  <span>Experience guard removes multi-year senior traps automatically</span>
                </li>
                <li className="flex items-center gap-2">
                  <CheckCircle2
                    className="h-4 w-4 shrink-0 text-success-text"
                    strokeWidth={1.75}
                    aria-hidden="true"
                  />
                  <span>Matching runs automatically as soon as you confirm your profile</span>
                </li>
              </ul>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-[18px]">Quick setup links</CardTitle>
              <CardDescription>Check your cities, remote preference, and minimum stipend.</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-wrap gap-2">
              <Button asChild variant="outline" className="min-h-[44px]">
                <Link href="/profile">Open profile</Link>
              </Button>
              <Button asChild variant="outline" className="min-h-[44px]">
                <Link href="/settings">Matching preferences</Link>
              </Button>
            </CardContent>
          </Card>
        </div>
      ) : null}

      {/* Calm Status & Budget Banners */}
      {hasConfirmedProfile && feed ? (
        <div className="flex flex-col gap-2">
          {feed.llm_unavailable_reason ? (
            <div
              role="status"
              className="flex items-start gap-2.5 rounded-[12px] border border-accent/25 bg-accent-soft px-4 py-3 text-[14px] text-text"
            >
              <Sparkles
                className="mt-0.5 h-4 w-4 shrink-0 text-accent"
                strokeWidth={1.75}
                aria-hidden="true"
              />
              <div>
                <span className="font-medium">{feed.llm_unavailable_reason}.</span>{" "}
                <span className="text-text-muted">
                  Your deterministic skill and deadline matches remain up to date.
                </span>
              </div>
            </div>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-2 text-[12px] text-text-muted">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="tabular-mono font-medium text-text">
                {feed.total} {feed.total === 1 ? "matching opening" : "matching openings"}
              </span>
              {lastRunStamp ? <span>Last updated {lastRunStamp} IST</span> : null}
              {feed.unembedded_isolated_count > 0 ? (
                <span>
                  · {feed.unembedded_isolated_count} newly ingested roles awaiting semantic indexing
                </span>
              ) : null}
            </div>
            <Link href="/saved" className="font-medium text-accent hover:underline">
              View saved &amp; applied →
            </Link>
          </div>
        </div>
      ) : null}

      {/* Today's Top Picks Spotlight (calm 3-card priority strip) */}
      {hasConfirmedProfile && topSpotlight.length > 0 ? (
        <section aria-label="Today's best matches" className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-[18px] font-semibold tracking-[-0.01em] text-text">
              Today&apos;s best matches
            </h2>
            <span className="text-[12px] text-text-muted">Top {topSpotlight.length} AI-reviewed fits</span>
          </div>
          <div className="grid gap-3 md:grid-cols-3">
            {topSpotlight.map((item) => (
              <button
                key={`spot-${item.job_id}`}
                type="button"
                onClick={() => setSelectedJobId(item.job_id)}
                className="flex min-w-0 flex-col justify-between rounded-[12px] border border-border bg-surface p-4 text-left transition-colors duration-150 hover:border-accent/50 cursor-pointer"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[12px] font-medium text-accent">
                      {item.job.company}
                    </div>
                    <div className="mt-1 line-clamp-2 text-[14px] font-semibold text-text">
                      {item.job.title}
                    </div>
                  </div>
                  <span className="tabular-mono shrink-0 rounded-full bg-success-soft px-2 py-0.5 text-[12px] font-semibold text-success-text">
                    {Math.round(item.final_score)}%
                  </span>
                </div>
                <p className="mt-2 line-clamp-2 text-[12px] text-text-muted">
                  {item.reasons?.[0] || "Strong deterministic skill alignment."}
                </p>
              </button>
            ))}
          </div>
        </section>
      ) : null}

      {/* Filter Bar */}
      {hasConfirmedProfile ? (
        <div
          aria-label="Filter matches"
          className="flex flex-wrap items-center gap-3 rounded-[12px] border border-border bg-surface p-3"
        >
          <div className="flex items-center gap-1.5 text-[12px] font-medium text-text-muted">
            <Filter className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
            <span>Type:</span>
          </div>
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Opportunity type">
            {(
              [
                ["all", "All"],
                ["internship", "Internships"],
                ["job", "Entry roles"],
              ] as const
            ).map(([value, label]) => (
              <Button
                key={value}
                type="button"
                size="sm"
                variant={opportunityFilter === value ? "primary" : "outline"}
                onClick={() => applyFilterUpdate({ opp: value })}
                className="min-h-[36px]"
              >
                {label}
              </Button>
            ))}
          </div>

          <div className="flex items-center gap-1.5 text-[12px] font-medium text-text-muted sm:ml-2">
            <SlidersHorizontal className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
            <span>Fit:</span>
          </div>
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Priority level">
            {(
              [
                ["all", "All fits"],
                ["apply_soon", "Apply soon"],
                ["good_fit", "Good fit"],
              ] as const
            ).map(([value, label]) => (
              <Button
                key={value}
                type="button"
                size="sm"
                variant={priorityFilter === value ? "primary" : "outline"}
                onClick={() => applyFilterUpdate({ pri: value })}
                className="min-h-[36px]"
              >
                {label}
              </Button>
            ))}
          </div>

          <div className="flex flex-wrap gap-1.5 sm:ml-auto" role="group" aria-label="Minimum score">
            {(
              [
                [null, "Any score"],
                [60, "60+"],
                [75, "75+"],
              ] as const
            ).map(([value, label]) => (
              <Button
                key={String(value)}
                type="button"
                size="sm"
                variant={minScoreFilter === value ? "primary" : "outline"}
                onClick={() => applyFilterUpdate({ minScore: value })}
                className="tabular-mono min-h-[36px]"
              >
                {label}
              </Button>
            ))}
          </div>
        </div>
      ) : null}

      {/* Error State */}
      {feedError ? (
        <div
          role="alert"
          className="flex flex-col gap-3 rounded-[12px] border border-danger/30 bg-danger-soft p-4 text-[14px] text-danger-text sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="flex items-start gap-2">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
            <span>{feedError}</span>
          </div>
          <Button type="button" variant="outline" size="sm" onClick={() => void fetchMatches({ offset: 0 })}>
            Try again
          </Button>
        </div>
      ) : null}

      {/* Loading State */}
      {loadingFeed ? (
        <div className="space-y-4" aria-label="Loading matches">
          {[1, 2, 3].map((i) => (
            <Card key={i}>
              <CardContent className="space-y-3">
                <div className="flex items-center gap-3">
                  <Skeleton className="h-10 w-10 rounded-[8px]" />
                  <div className="flex-1 space-y-2">
                    <Skeleton className="h-4 w-2/3" />
                    <Skeleton className="h-3 w-1/3" />
                  </div>
                </div>
                <Skeleton className="h-10 w-full" />
              </CardContent>
            </Card>
          ))}
        </div>
      ) : null}

      {/* Empty States */}
      {!loadingFeed && !feedError && items.length === 0 ? (
        hasConfirmedProfile ? (
          <EmptyState
            title={hasActiveFilters ? "No matches pass these filters" : "No matched openings yet"}
            description={
              hasActiveFilters
                ? "Try widening your fit score, opportunity type, or city preferences."
                : "Click Refresh matches above to evaluate your confirmed profile against the latest India job pool."
            }
            action={
              hasActiveFilters ? (
                <Button
                  type="button"
                  variant="outline"
                  className="min-h-[44px]"
                  onClick={() => applyFilterUpdate({ opp: "all", pri: "all", minScore: null })}
                >
                  Clear filters
                </Button>
              ) : (
                <Button
                  type="button"
                  variant="primary"
                  disabled={isRefreshing}
                  className="min-h-[44px]"
                  onClick={handleStartRefresh}
                >
                  Refresh matches
                </Button>
              )
            }
          />
        ) : (
          <EmptyState
            title="Confirm your profile to see matches"
            description="We only run daily matching against skills and preferences you have reviewed and confirmed."
            action={
              <Button asChild variant="outline" className="min-h-[44px]">
                <Link href={hasDraftProfile ? "/profile" : "/onboarding"}>
                  {hasDraftProfile ? "Review draft profile" : "Upload resume"}
                </Link>
              </Button>
            }
          />
        )
      ) : null}

      {/* Ranked Feed + Desktop Master-Detail Split */}
      {!loadingFeed && items.length > 0 ? (
        <div className="lg:grid lg:grid-cols-12 lg:items-start lg:gap-6">
          <div className="space-y-4 lg:col-span-6 xl:col-span-5">
            {/* Tier 1 Section (AI Reviewed) */}
            {tier1Items.length > 0 ? (
              <div className="space-y-3" aria-label="AI-reviewed top matches">
                <div className="flex items-center justify-between px-1">
                  <span className="text-[12px] font-semibold uppercase tracking-wide text-accent">
                    Tier 1 · AI-reviewed shortlist ({tier1Items.length})
                  </span>
                </div>
                {tier1Items.map((item) => (
                  <OpportunityCard
                    key={item.job_id}
                    item={item}
                    selected={selectedItem?.job_id === item.job_id}
                    busyStatus={Boolean(busyJobIds[item.job_id])}
                    onSelect={(jid) => setSelectedJobId(jid)}
                    onStatusChange={handleStatusChange}
                  />
                ))}
              </div>
            ) : null}

            {/* Tier 2 Section (Deterministic Candidates) */}
            {tier2Items.length > 0 ? (
              <div className="space-y-3 pt-2" aria-label="Deterministic score matches">
                <div className="flex items-center justify-between border-t border-border px-1 pt-4">
                  <span className="text-[12px] font-semibold uppercase tracking-wide text-text-muted">
                    Tier 2 · Deterministic skill &amp; semantic matches ({tier2Items.length})
                  </span>
                </div>
                {tier2Items.map((item) => (
                  <OpportunityCard
                    key={item.job_id}
                    item={item}
                    selected={selectedItem?.job_id === item.job_id}
                    busyStatus={Boolean(busyJobIds[item.job_id])}
                    onSelect={(jid) => setSelectedJobId(jid)}
                    onStatusChange={handleStatusChange}
                  />
                ))}
              </div>
            ) : null}

            {/* Pagination Load More */}
            {feed && items.length < feed.total ? (
              <div className="pt-2">
                <Button
                  type="button"
                  variant="outline"
                  disabled={loadingMore}
                  onClick={() => void fetchMatches({ offset: items.length, append: true })}
                  className="min-h-[44px] w-full"
                >
                  {loadingMore
                    ? "Loading more..."
                    : `Show more (${feed.total - items.length} remaining)`}
                </Button>
              </div>
            ) : null}
          </div>

          {/* Desktop Right Detail Pane (>= 1024px) */}
          <aside className="hidden lg:sticky lg:top-6 lg:col-span-6 lg:block xl:col-span-7">
            <OpportunityDetailPanel
              detail={activeDetail}
              loading={Boolean(selectedJobId && detailLoadingId === selectedJobId && !detailByJobId[selectedJobId])}
              errorMessage={detailError}
              busyStatus={Boolean(selectedItem && busyJobIds[selectedItem.job_id])}
              showOpenFullLink
              onStatusChange={handleStatusChange}
              onDeleteCaptured={handleDeleteCaptured}
            />
          </aside>
        </div>
      ) : null}
    </div>
  );
}
