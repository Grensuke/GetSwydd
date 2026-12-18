"use client";

import {
  AlertCircle,
  ArrowRight,
  ArrowUpRight,
  Briefcase,
  CheckCircle2,
  Clock,
  ExternalLink,
  FilePlus2,
  Filter,
  Loader2,
  MapPin,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Sparkles,
  Target,
  X,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { toast } from "sonner";

import { CompanyAvatar } from "@/components/company-avatar";
import { EmptyState } from "@/components/empty-state";
import { OpportunityCard } from "@/components/opportunity-card";
import { OpportunityDetailPanel } from "@/components/opportunity-detail-panel";
import { SkillChip } from "@/components/skill-chip";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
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
import {
  formatCompensation,
  formatDeadlineInfo,
  formatLocationLabel,
  formatPriorityMeta,
  formatTimestampIst,
  getSafeExternalUrl,
} from "@/lib/job-format";
import { cn } from "@/lib/utils";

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

function getTimeGreeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

function subscribeNoop(): () => void {
  return () => {};
}

function SignalBar({
  label,
  value,
  displayText,
}: {
  label: string;
  value: number;
  displayText: string;
}) {
  const clamped = Math.max(0, Math.min(100, Math.round(value)));
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-[12px]">
        <span className="font-medium text-text">{label}</span>
        <span className="tabular-mono font-semibold text-[#183F60] dark:text-[#b9e3df]">
          {displayText}
        </span>
      </div>
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#183F60]/12 dark:bg-[#0b1c2c]/60">
        <div
          className="h-full rounded-full bg-gradient-to-r from-[#183F60] via-[#277ea3] to-[#65bed0] transition-all duration-300 dark:from-[#277ea3] dark:to-[#b9e3df]"
          style={{ width: `${clamped}%` }}
        />
      </div>
    </div>
  );
}

export function MatchesDashboard({
  firstName,
  emailVerified,
  hasConfirmedProfile,
  hasDraftProfile,
  activeResumeFilename,
  initialMatches,
  initialErrorMessage = null,
}: MatchesDashboardProps) {
  const greeting = useSyncExternalStore(subscribeNoop, getTimeGreeting, () => "Good morning");
  const [feed, setFeed] = useState<MatchListResponse | null>(initialMatches);
  const [loadingFeed, setLoadingFeed] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [feedError, setFeedError] = useState<string | null>(initialErrorMessage);

  const [opportunityFilter, setOpportunityFilter] = useState<"all" | "internship" | "job">("all");
  const [priorityFilter, setPriorityFilter] = useState<"all" | ApplyPriority>("all");
  const [minScoreFilter, setMinScoreFilter] = useState<number | null>(null);
  const [searchQuery, setSearchQuery] = useState("");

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

  const rawItems = useMemo(() => feed?.items ?? [], [feed]);
  const items = useMemo(() => {
    const needle = searchQuery.trim().toLowerCase();
    if (!needle) return rawItems;
    return rawItems.filter((item) => {
      const haystack = [
        item.job.title,
        item.job.company,
        formatLocationLabel(item.job),
        ...(item.matched_skills ?? []),
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(needle);
    });
  }, [rawItems, searchQuery]);

  const tier1Items = useMemo(() => items.filter((x) => x.llm_reranked), [items]);
  const tier2Items = useMemo(() => items.filter((x) => !x.llm_reranked), [items]);

  const hasActiveFilters =
    opportunityFilter !== "all" ||
    priorityFilter !== "all" ||
    minScoreFilter !== null ||
    searchQuery.trim().length > 0;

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

  const topScore = useMemo(() => {
    if (rawItems.length === 0) return null;
    return Math.round(Math.max(...rawItems.map((x) => x.final_score)));
  }, [rawItems]);

  const applySoonCount = useMemo(
    () =>
      rawItems.filter(
        (x) =>
          formatPriorityMeta(x.priority, x.job.deadline, x.job.deadline_source).label ===
          "Apply soon",
      ).length,
    [rawItems],
  );

  const savedCount = useMemo(
    () => rawItems.filter((x) => x.user_status === "saved" || x.user_status === "applied").length,
    [rawItems],
  );

  const lastRunStamp = formatTimestampIst(refreshRun?.finished_at ?? refreshRun?.started_at);

  const featuredDeadline = selectedItem
    ? formatDeadlineInfo(selectedItem.job.deadline, selectedItem.job.deadline_source)
    : null;
  const featuredPriority = selectedItem
    ? formatPriorityMeta(
        selectedItem.priority,
        selectedItem.job.deadline,
        selectedItem.job.deadline_source,
      )
    : null;
  const featuredApplyHref = selectedItem ? getSafeExternalUrl(selectedItem.job.apply_url) : null;

  return (
    <div className="flex flex-col gap-3.5 lg:h-full lg:min-h-0">
      {/* Compact Header Strip */}
      <div className="flex shrink-0 flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h1 className="text-[24px] font-semibold leading-tight tracking-[-0.03em] text-text sm:text-[28px]">
              {greeting}, {firstName}
            </h1>
            <p className="text-[13px] text-text-muted sm:text-[14px]">
              {hasConfirmedProfile
                ? `${feed?.total ?? 0} matching openings · ${applySoonCount} apply soon`
                : hasDraftProfile
                  ? "Draft profile awaiting confirmation"
                  : "Upload your resume to unlock ranked matches"}
            </p>
          </div>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <div className="flex h-9 items-center gap-2 rounded-full border border-border/80 bg-surface px-3 shadow-[0_1px_4px_rgba(24,63,96,0.03)]">
            <Search className="h-3.5 w-3.5 shrink-0 text-[#277ea3]" strokeWidth={1.75} aria-hidden="true" />
            <label htmlFor="quick-match-search" className="sr-only">
              Filter openings by title, company, or skill
            </label>
            <input
              id="quick-match-search"
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Filter role, company, skill..."
              className="w-[155px] bg-transparent text-[12px] text-text placeholder:text-text-muted focus:outline-none sm:w-[190px]"
            />
            {searchQuery ? (
              <button
                type="button"
                aria-label="Clear search"
                onClick={() => setSearchQuery("")}
                className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-surface-muted text-text-muted hover:text-text"
              >
                <X className="h-3 w-3" aria-hidden="true" />
              </button>
            ) : null}
          </div>

          <Link
            href="/capture"
            className="inline-flex min-h-[38px] items-center gap-1.5 rounded-full border border-border/80 bg-surface px-3.5 py-1.5 text-[12.5px] font-medium text-text shadow-[0_1px_6px_rgba(24,63,96,0.04)] transition-colors hover:bg-surface-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <FilePlus2 className="h-3.5 w-3.5 text-[#277ea3]" strokeWidth={1.75} aria-hidden="true" />
            <span>Add opening</span>
          </Link>

          {hasConfirmedProfile ? (
            <button
              type="button"
              disabled={isRefreshing}
              onClick={handleStartRefresh}
              className="inline-flex min-h-[38px] cursor-pointer items-center gap-1.5 rounded-full bg-[#183F60] px-4 py-1.5 text-[12.5px] font-medium text-[#eaf4e6] shadow-[0_4px_14px_rgba(24,63,96,0.18)] transition-colors hover:bg-[#277ea3] disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent dark:bg-[#65bed0] dark:text-[#0b1c2c] dark:hover:bg-[#b9e3df]"
            >
              {isRefreshing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" strokeWidth={1.75} aria-hidden="true" />
              ) : (
                <RefreshCw className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
              )}
              <span>{isRefreshing ? "Refreshing matches..." : "Refresh matches"}</span>
            </button>
          ) : (
            <Link
              href={hasDraftProfile ? "/profile" : "/onboarding"}
              className="inline-flex min-h-[38px] items-center gap-1.5 rounded-full bg-[#183F60] px-4 py-1.5 text-[12.5px] font-medium text-[#eaf4e6] shadow-[0_4px_14px_rgba(24,63,96,0.18)] transition-colors hover:bg-[#277ea3] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent dark:bg-[#65bed0] dark:text-[#0b1c2c]"
            >
              <span>{hasDraftProfile ? "Review & confirm profile" : "Upload resume"}</span>
              <ArrowRight className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
            </Link>
          )}
        </div>
      </div>

      {/* Full-Width 3-Column Bento Workspace */}
      <div className="grid grid-cols-1 gap-3.5 lg:min-h-0 lg:flex-1 lg:grid-cols-12">
        {/* COL 1 (5/12): KPI Trio + Internally Scrollable Ranked Openings */}
        <div className="flex flex-col gap-3.5 lg:col-span-5 lg:min-h-0">
          <div className="grid shrink-0 grid-cols-3 gap-2.5 sm:gap-3">
            <div className="rounded-[18px] border border-border/80 bg-surface p-3.5 shadow-[var(--shadow-float)]">
              <div className="flex items-center justify-between gap-1.5">
                <span className="inline-flex h-7 w-7 items-center justify-center rounded-full bg-surface-muted text-[#183F60] dark:text-[#65bed0]">
                  <Briefcase className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                </span>
                <span className="tabular-mono whitespace-nowrap rounded-full bg-[#b9e3df] px-2 py-0.5 text-[10.5px] font-semibold text-[#183F60] sm:text-[11px] dark:bg-[#65bed0]/25 dark:text-[#b9e3df]">
                  +{tier1Items.length} AI
                </span>
              </div>
              <div className="tabular-mono mt-2.5 text-[24px] font-semibold leading-none tracking-[-0.03em] text-text sm:text-[26px]">
                {feed?.total ?? 0}
              </div>
              <p className="mt-1 truncate text-[11.5px] text-text-muted">Matching pool</p>
            </div>

            <div className="rounded-[18px] border border-border/80 bg-surface p-3.5 shadow-[var(--shadow-float)]">
              <div className="flex items-center justify-between gap-1.5">
                <span className="inline-flex h-7 w-7 items-center justify-center rounded-full bg-surface-muted text-[#183F60] dark:text-[#65bed0]">
                  <Sparkles className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                </span>
                <span className="whitespace-nowrap rounded-full bg-[#65bed0]/30 px-2 py-0.5 text-[10.5px] font-semibold text-[#183F60] sm:text-[11px] dark:bg-[#277ea3]/40 dark:text-[#eaf4e6]">
                  {feed?.scoring_mode === "skill_only" ? "Skill" : "Hybrid"}
                </span>
              </div>
              <div className="tabular-mono mt-2.5 text-[24px] font-semibold leading-none tracking-[-0.03em] text-text sm:text-[26px]">
                {topScore !== null ? `${topScore}%` : "—"}
              </div>
              <p className="mt-1 truncate text-[11.5px] text-text-muted">Top fit score</p>
            </div>

            <div className="rounded-[18px] border border-border/80 bg-surface p-3.5 shadow-[var(--shadow-float)]">
              <div className="flex items-center justify-between gap-1.5">
                <span className="inline-flex h-7 w-7 items-center justify-center rounded-full bg-surface-muted text-[#183F60] dark:text-[#65bed0]">
                  <Clock className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                </span>
                <span className="tabular-mono whitespace-nowrap rounded-full bg-[#eaf4e6] px-2 py-0.5 text-[10.5px] font-semibold text-[#183F60] sm:text-[11px] dark:bg-[#183F60] dark:text-[#b9e3df]">
                  {savedCount} saved
                </span>
              </div>
              <div className="tabular-mono mt-2.5 text-[24px] font-semibold leading-none tracking-[-0.03em] text-text sm:text-[26px]">
                {applySoonCount}
              </div>
              <p className="mt-1 truncate text-[11.5px] text-text-muted">Apply soon</p>
            </div>
          </div>

          <section
            aria-label="Ranked openings"
            className="flex flex-col rounded-[20px] border border-border/80 bg-surface p-4 shadow-[var(--shadow-float)] lg:min-h-0 lg:flex-1"
          >
            <div className="flex shrink-0 flex-col gap-2 border-b border-border/70 pb-3">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-[16px] font-semibold tracking-[-0.01em] text-text">
                  Ranked openings
                </h2>
                {lastRunStamp ? (
                  <span className="text-[11px] text-text-muted">Updated {lastRunStamp} IST</span>
                ) : null}
              </div>

              {hasConfirmedProfile ? (
                <div className="flex flex-wrap items-center gap-1" aria-label="Filter matches">
                  <span className="sr-only">
                    <Filter className="h-3.5 w-3.5" aria-hidden="true" />
                    <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
                  </span>
                  {(
                    [
                      ["all", "All"],
                      ["internship", "Internships"],
                      ["job", "Entry roles"],
                    ] as const
                  ).map(([value, label]) => (
                    <button
                      key={value}
                      type="button"
                      onClick={() => applyFilterUpdate({ opp: value })}
                      className={cn(
                        "inline-flex min-h-[28px] cursor-pointer items-center rounded-full px-2.5 text-[11.5px] font-medium transition-colors",
                        opportunityFilter === value
                          ? "bg-[#183F60] text-[#eaf4e6] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
                          : "border border-border/80 bg-surface-muted/60 text-text-muted hover:text-text",
                      )}
                    >
                      {label}
                    </button>
                  ))}

                  {(
                    [
                      ["apply_soon", "Apply soon"],
                      ["good_fit", "Good fit"],
                    ] as const
                  ).map(([value, label]) => (
                    <button
                      key={value}
                      type="button"
                      onClick={() =>
                        applyFilterUpdate({ pri: priorityFilter === value ? "all" : value })
                      }
                      className={cn(
                        "inline-flex min-h-[28px] cursor-pointer items-center rounded-full px-2.5 text-[11.5px] font-medium transition-colors",
                        priorityFilter === value
                          ? "bg-[#183F60] text-[#eaf4e6] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
                          : "border border-border/80 bg-surface-muted/60 text-text-muted hover:text-text",
                      )}
                    >
                      {label}
                    </button>
                  ))}

                  {(
                    [
                      [null, "Any score"],
                      [60, "60+"],
                      [75, "75+"],
                    ] as const
                  ).map(([value, label]) => (
                    <button
                      key={String(value)}
                      type="button"
                      onClick={() => applyFilterUpdate({ minScore: value })}
                      className={cn(
                        "tabular-mono inline-flex min-h-[28px] cursor-pointer items-center rounded-full px-2.5 text-[11.5px] font-medium transition-colors",
                        minScoreFilter === value
                          ? "bg-[#183F60] text-[#eaf4e6] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
                          : "border border-border/80 bg-surface-muted/60 text-text-muted hover:text-text",
                      )}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              ) : null}
            </div>

            <div className="mt-3 space-y-2.5 lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:pr-1">
              {feedError ? (
                <div
                  role="alert"
                  className="flex flex-col gap-3 rounded-[14px] border border-danger/30 bg-danger-soft p-3.5 text-[13px] text-danger-text sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="flex items-start gap-2">
                    <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                    <span>{feedError}</span>
                  </div>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => void fetchMatches({ offset: 0 })}
                  >
                    Try again
                  </Button>
                </div>
              ) : null}

              {loadingFeed ? (
                <div className="space-y-2.5" aria-label="Loading matches">
                  {[1, 2, 3].map((i) => (
                    <div
                      key={i}
                      className="flex items-center gap-3 rounded-[14px] border border-border p-3"
                    >
                      <Skeleton className="h-8 w-12 rounded-md" />
                      <div className="flex-1 space-y-2">
                        <Skeleton className="h-3.5 w-2/3" />
                        <Skeleton className="h-3 w-1/3" />
                      </div>
                    </div>
                  ))}
                </div>
              ) : null}

              {!loadingFeed && !feedError && items.length === 0 ? (
                hasConfirmedProfile ? (
                  <EmptyState
                    title={hasActiveFilters ? "No matches pass these filters" : "No matched openings yet"}
                    description={
                      hasActiveFilters
                        ? "Try widening your fit score, opportunity type, or search terms."
                        : "Click Refresh matches above to evaluate your confirmed profile against the latest India job pool."
                    }
                    action={
                      hasActiveFilters ? (
                        <Button
                          type="button"
                          variant="outline"
                          className="min-h-[40px]"
                          onClick={() => {
                            setSearchQuery("");
                            applyFilterUpdate({ opp: "all", pri: "all", minScore: null });
                          }}
                        >
                          Clear filters
                        </Button>
                      ) : (
                        <Button
                          type="button"
                          variant="primary"
                          disabled={isRefreshing}
                          className="min-h-[40px]"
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
                      <Button asChild variant="outline" className="min-h-[40px]">
                        <Link href={hasDraftProfile ? "/profile" : "/onboarding"}>
                          {hasDraftProfile ? "Review draft profile" : "Upload resume"}
                        </Link>
                      </Button>
                    }
                  />
                )
              ) : null}

              {!loadingFeed && items.length > 0 ? (
                <div className="space-y-3">
                  {tier1Items.length > 0 ? (
                    <div className="space-y-2" aria-label="AI-reviewed top matches">
                      <div className="px-1 text-[11px] font-semibold uppercase tracking-[0.06em] text-[#183F60] dark:text-[#65bed0]">
                        Tier 1 · AI-reviewed shortlist ({tier1Items.length})
                      </div>
                      {tier1Items.map((item) => (
                        <OpportunityCard
                          key={item.job_id}
                          item={item}
                          variant="schedule"
                          selected={selectedItem?.job_id === item.job_id}
                          busyStatus={Boolean(busyJobIds[item.job_id])}
                          onSelect={(jid) => setSelectedJobId(jid)}
                          onStatusChange={handleStatusChange}
                        />
                      ))}
                    </div>
                  ) : null}

                  {tier2Items.length > 0 ? (
                    <div className="space-y-2 pt-1" aria-label="Deterministic score matches">
                      <div className="border-t border-border/70 px-1 pt-2.5 text-[11px] font-semibold uppercase tracking-[0.06em] text-text-muted">
                        Tier 2 · Deterministic skill &amp; semantic matches ({tier2Items.length})
                      </div>
                      {tier2Items.map((item) => (
                        <OpportunityCard
                          key={item.job_id}
                          item={item}
                          variant="schedule"
                          selected={selectedItem?.job_id === item.job_id}
                          busyStatus={Boolean(busyJobIds[item.job_id])}
                          onSelect={(jid) => setSelectedJobId(jid)}
                          onStatusChange={handleStatusChange}
                        />
                      ))}
                    </div>
                  ) : null}

                  {feed && rawItems.length < feed.total ? (
                    <div className="pt-1">
                      <Button
                        type="button"
                        variant="outline"
                        disabled={loadingMore}
                        onClick={() => void fetchMatches({ offset: rawItems.length, append: true })}
                        className="min-h-[38px] w-full rounded-full"
                      >
                        {loadingMore
                          ? "Loading more..."
                          : `Show more (${feed.total - rawItems.length} remaining)`}
                      </Button>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          </section>
        </div>

        {/* COL 2 (4/12): Spotlight Hero + Scrollable Selected Role Brief */}
        <div className="flex flex-col gap-3.5 lg:col-span-4 lg:min-h-0">
          <section
            aria-label="Featured opportunity"
            className="shrink-0 rounded-[20px] border border-[#277ea3]/20 bg-gradient-to-br from-[#ffffff] via-[#eaf4e6] to-[#b9e3df]/85 p-4 shadow-[var(--shadow-float)] dark:border-[#65bed0]/25 dark:from-[#122b42] dark:via-[#163653] dark:to-[#183F60]"
          >
            {hasConfirmedProfile && selectedItem ? (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-[#ffffff]/90 px-2.5 py-0.5 text-[11.5px] font-medium text-[#183F60] dark:bg-[#0b1c2c]/65 dark:text-[#eaf4e6]">
                    <Clock className="h-3 w-3 text-[#277ea3] dark:text-[#65bed0]" strokeWidth={1.75} aria-hidden="true" />
                    <span>
                      Top pick · {featuredPriority?.label}
                      {featuredDeadline?.formattedDate ? ` · ${featuredDeadline.formattedDate}` : ""}
                    </span>
                  </span>

                  <div className="flex flex-wrap items-center gap-1">
                    {feed?.scoring_mode === "skill_only" ? (
                      <Badge variant="neutral">Skill-only scoring</Badge>
                    ) : null}
                    <span className="inline-flex items-center gap-1 rounded-full bg-[#ffffff]/90 px-2.5 py-0.5 text-[11.5px] font-medium text-[#183F60] dark:bg-[#0b1c2c]/65 dark:text-[#eaf4e6]">
                      <Sparkles className="h-3 w-3 text-[#277ea3] dark:text-[#65bed0]" strokeWidth={1.75} aria-hidden="true" />
                      <span>{selectedItem.llm_reranked ? "AI reviewed" : "Score match"}</span>
                    </span>
                  </div>
                </div>

                <div className="flex items-start gap-3">
                  <CompanyAvatar company={selectedItem.job.company} size="md" />
                  <div className="min-w-0 flex-1">
                    <h2 className="line-clamp-2 text-[17px] font-semibold leading-snug tracking-[-0.02em] text-text sm:text-[18px]">
                      {selectedItem.job.title}
                    </h2>
                    <div className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[12px] text-text-muted">
                      <span className="font-medium text-text">{selectedItem.job.company}</span>
                      <span className="inline-flex items-center gap-1">
                        <MapPin className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
                        <span>{formatLocationLabel(selectedItem.job)}</span>
                      </span>
                      <span className="tabular-mono font-medium text-text">
                        {formatCompensation(selectedItem.job)}
                      </span>
                    </div>
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
                  <div className="flex flex-wrap items-center gap-1">
                    <span className="tabular-mono rounded-full bg-[#183F60] px-2.5 py-0.5 text-[11.5px] font-semibold text-[#eaf4e6] dark:bg-[#65bed0] dark:text-[#0b1c2c]">
                      {Math.round(selectedItem.final_score)}% match
                    </span>
                    {(selectedItem.matched_skills ?? []).slice(0, 2).map((skill) => (
                      <SkillChip key={`hero-skill-${skill}`} name={skill} variant="matched" />
                    ))}
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                    <Link
                      href={`/jobs/${selectedItem.job_id}`}
                      className="inline-flex min-h-[34px] items-center gap-1 rounded-full border border-[#183F60]/15 bg-[#ffffff]/90 px-3 py-1 text-[12px] font-medium text-[#183F60] transition-colors hover:bg-[#ffffff] dark:border-[#65bed0]/30 dark:bg-[#0b1c2c]/65 dark:text-[#eaf4e6]"
                    >
                      <span>Open brief</span>
                      <ArrowUpRight className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                    </Link>
                    {featuredApplyHref ? (
                      <a
                        href={featuredApplyHref}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex min-h-[34px] items-center gap-1 rounded-full bg-[#183F60] px-3.5 py-1 text-[12px] font-semibold text-[#eaf4e6] transition-colors hover:bg-[#277ea3] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
                      >
                        <span>Apply directly</span>
                        <ExternalLink className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
                      </a>
                    ) : null}
                  </div>
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-[#ffffff]/90 px-2.5 py-0.5 text-[11.5px] font-medium text-[#183F60] dark:bg-[#0b1c2c]/65 dark:text-[#eaf4e6]">
                    <Target className="h-3 w-3 text-[#277ea3] dark:text-[#65bed0]" strokeWidth={1.75} aria-hidden="true" />
                    <span>
                      {!hasConfirmedProfile
                        ? hasDraftProfile
                          ? "Step 2 · Confirm profile"
                          : "Step 1 · Resume upload"
                        : "Ready for matching"}
                    </span>
                  </span>
                  <span className="inline-flex items-center gap-1 rounded-full bg-[#ffffff]/90 px-2.5 py-0.5 text-[11.5px] font-medium text-[#183F60] dark:bg-[#0b1c2c]/65 dark:text-[#eaf4e6]">
                    Zero PII stored
                  </span>
                </div>

                <div>
                  <h2 className="text-[18px] font-semibold leading-tight tracking-[-0.02em] text-text">
                    {!hasConfirmedProfile
                      ? hasDraftProfile
                        ? "Confirm your skills & preferences"
                        : "Next step: Resume upload"
                      : "Run a fresh match sweep"}
                  </h2>
                  <p className="mt-1 text-[13px] text-text-muted">
                    {activeResumeFilename
                      ? `Active file: ${activeResumeFilename} · Experience guard strips senior traps.`
                      : "Upload a PDF or Word (.docx) resume under 5 MB to start deterministic + vector matching."}
                  </p>
                </div>

                <div className="flex items-center justify-between gap-2 pt-0.5">
                  <span className="inline-flex items-center gap-1 text-[12px] font-medium text-text">
                    <CheckCircle2 className="h-3.5 w-3.5 text-success-text" aria-hidden="true" />
                    Line-proofed skills
                  </span>

                  {hasConfirmedProfile ? (
                    <button
                      type="button"
                      disabled={isRefreshing}
                      onClick={handleStartRefresh}
                      className="inline-flex min-h-[34px] cursor-pointer items-center gap-1 rounded-full bg-[#183F60] px-3.5 py-1 text-[12px] font-semibold text-[#eaf4e6] hover:bg-[#277ea3] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
                    >
                      <RefreshCw className="h-3 w-3" aria-hidden="true" />
                      <span>Run refresh</span>
                    </button>
                  ) : (
                    <Link
                      href={hasDraftProfile ? "/profile" : "/onboarding"}
                      className="inline-flex min-h-[34px] items-center gap-1 rounded-full bg-[#183F60] px-3.5 py-1 text-[12px] font-semibold text-[#eaf4e6] hover:bg-[#277ea3] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
                    >
                      <span>{hasDraftProfile ? "Open draft" : "Upload resume"}</span>
                      <ArrowRight className="h-3 w-3" aria-hidden="true" />
                    </Link>
                  )}
                </div>
              </div>
            )}
          </section>

          <div className="lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:pr-0.5">
            {hasConfirmedProfile && items.length > 0 ? (
              <OpportunityDetailPanel
                detail={activeDetail}
                loading={Boolean(
                  selectedJobId && detailLoadingId === selectedJobId && !detailByJobId[selectedJobId],
                )}
                errorMessage={detailError}
                busyStatus={Boolean(selectedItem && busyJobIds[selectedItem.job_id])}
                showOpenFullLink
                compact
                onStatusChange={handleStatusChange}
                onDeleteCaptured={handleDeleteCaptured}
              />
            ) : (
              <div className="flex h-full flex-col justify-between gap-4 rounded-[20px] border border-border/80 bg-surface p-4 shadow-[var(--shadow-float)]">
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="text-[16px] font-semibold text-text">Action items</h2>
                    <span className="rounded-full bg-[#b9e3df]/60 px-2.5 py-0.5 text-[11px] font-semibold text-[#183F60] dark:bg-[#65bed0]/20 dark:text-[#b9e3df]">
                      Setup checklist
                    </span>
                  </div>
                  <ul className="mt-3 space-y-2 text-[12.5px]">
                    <li className="flex items-center justify-between gap-2 rounded-[12px] bg-surface-muted px-3 py-2.5">
                      <span className="flex items-center gap-2 font-medium text-text">
                        <CheckCircle2
                          className={cn(
                            "h-4 w-4 shrink-0",
                            activeResumeFilename ? "text-[#277ea3]" : "text-text-muted",
                          )}
                          aria-hidden="true"
                        />
                        Upload PDF or DOCX resume
                      </span>
                      <Link
                        href="/onboarding"
                        className="rounded-full bg-surface px-2.5 py-0.5 text-[11px] font-medium text-text-muted hover:text-text"
                      >
                        {activeResumeFilename ? "Done" : "Step 1"}
                      </Link>
                    </li>

                    <li className="flex items-center justify-between gap-2 rounded-[12px] bg-surface-muted px-3 py-2.5">
                      <span className="flex items-center gap-2 font-medium text-text">
                        <CheckCircle2
                          className={cn(
                            "h-4 w-4 shrink-0",
                            hasConfirmedProfile ? "text-[#277ea3]" : "text-text-muted",
                          )}
                          aria-hidden="true"
                        />
                        Verify extracted skills &amp; proof
                      </span>
                      <Link
                        href="/profile"
                        className="rounded-full bg-surface px-2.5 py-0.5 text-[11px] font-medium text-text-muted hover:text-text"
                      >
                        {hasConfirmedProfile ? "Done" : "Step 2"}
                      </Link>
                    </li>

                    <li className="flex items-center justify-between gap-2 rounded-[12px] bg-surface-muted px-3 py-2.5">
                      <span className="flex items-center gap-2 font-medium text-text">
                        <CheckCircle2 className="h-4 w-4 shrink-0 text-text-muted" aria-hidden="true" />
                        Set Indian hubs &amp; stipend floor
                      </span>
                      <Link
                        href="/settings"
                        className="rounded-full bg-surface px-2.5 py-0.5 text-[11px] font-medium text-text-muted hover:text-text"
                      >
                        Open
                      </Link>
                    </li>
                  </ul>
                </div>

                <div className="rounded-[14px] border border-border/70 bg-surface-muted/70 p-3 text-[12px] text-text-muted">
                  <span className="font-semibold text-text">Privacy &amp; Experience Guard: </span>
                  Sensitive identifiers are dropped at parse time, and multi-year senior listings are filtered out automatically.
                </div>
              </div>
            )}
          </div>
        </div>

        {/* COL 3 (3/12): Highlights + Score Signals & Quick Filters */}
        <aside className="flex flex-col gap-3.5 lg:col-span-3 lg:min-h-0">
          <div className="shrink-0 rounded-[20px] border border-border/80 bg-surface p-4 shadow-[var(--shadow-float)]">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-[16px] font-semibold tracking-[-0.01em] text-text">
                Highlights
              </h2>
              <span className="rounded-full bg-surface-muted px-2.5 py-0.5 text-[11px] font-medium text-text-muted">
                Latest sync
              </span>
            </div>

            <ul className="mt-3 space-y-2.5 text-[12.5px] leading-snug text-text-muted">
              <li className="flex items-start gap-2.5">
                <span className="mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-accent-soft text-[#183F60] dark:text-[#65bed0]">
                  <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                </span>
                <span className="line-clamp-3">
                  {selectedItem?.reasons?.[0] ||
                    "Deterministic overlap + semantic similarity rank active openings fairly."}
                </span>
              </li>

              {feed?.unembedded_isolated_count && feed.unembedded_isolated_count > 0 ? (
                <li className="flex items-start gap-2.5">
                  <span className="mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-warning-soft text-warning-text">
                    <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                  </span>
                  <span>
                    {feed.unembedded_isolated_count} newly ingested roles awaiting semantic indexing.
                  </span>
                </li>
              ) : null}

              {feed?.llm_unavailable_reason ? (
                <li className="flex items-start gap-2.5">
                  <span className="mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-accent-soft text-accent">
                    <AlertCircle className="h-3.5 w-3.5" aria-hidden="true" />
                  </span>
                  <span>{feed.llm_unavailable_reason}.</span>
                </li>
              ) : null}

              <li className="flex items-start gap-2.5">
                <span className="mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-success-soft text-success-text">
                  <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                </span>
                <span>
                  {emailVerified
                    ? `${applySoonCount} high-urgency deadlines tracked across your active feed.`
                    : "Verify your email above to enable deadline & match alerts."}
                </span>
              </li>
            </ul>

            <div className="mt-3 flex items-center justify-between border-t border-border/70 pt-2.5 text-[12px] font-medium">
              <Link
                href="/saved"
                className="inline-flex items-center gap-1 text-[#183F60] hover:underline dark:text-[#65bed0]"
              >
                <span>View saved &amp; applied</span>
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
              <Link href="/notifications" className="text-text-muted hover:text-text hover:underline">
                Alerts
              </Link>
            </div>
          </div>

          <section
            aria-label="Match signals and quick filters"
            className="flex flex-col justify-between gap-4 rounded-[20px] border border-[#277ea3]/20 bg-gradient-to-br from-[#ffffff] via-[#eaf4e6]/85 to-[#b9e3df]/80 p-4 shadow-[var(--shadow-float)] dark:border-[#65bed0]/25 dark:from-[#122b42] dark:via-[#163653] dark:to-[#183F60] lg:min-h-0 lg:flex-1 lg:overflow-y-auto"
          >
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-[15px] font-semibold text-text">
                  {selectedItem ? "Fit telemetry" : "Match readiness"}
                </h2>
                <span className="rounded-full bg-[#ffffff]/85 px-2.5 py-0.5 text-[11px] font-medium text-[#183F60] dark:bg-[#0b1c2c]/65 dark:text-[#b9e3df]">
                  {selectedItem ? `${Math.round(selectedItem.final_score)}% total` : "Pipeline"}
                </span>
              </div>

              {selectedItem ? (
                <div className="space-y-2.5">
                  <SignalBar
                    label="Skill overlap"
                    value={selectedItem.skill_overlap_score}
                    displayText={`${Math.round(selectedItem.skill_overlap_score)}%`}
                  />
                  <SignalBar
                    label="Candidate score"
                    value={selectedItem.candidate_score}
                    displayText={`${Math.round(selectedItem.candidate_score)}%`}
                  />
                  <SignalBar
                    label="Semantic fit"
                    value={selectedItem.semantic_score ?? selectedItem.skill_overlap_score}
                    displayText={
                      selectedItem.semantic_score !== null &&
                      selectedItem.semantic_score !== undefined
                        ? `${Math.round(selectedItem.semantic_score)}%`
                        : "Skill-only"
                    }
                  />
                  <SignalBar
                    label="AI fit review"
                    value={selectedItem.llm_fit_score ?? selectedItem.final_score}
                    displayText={
                      selectedItem.llm_reranked &&
                      selectedItem.llm_fit_score !== null &&
                      selectedItem.llm_fit_score !== undefined
                        ? `${Math.round(selectedItem.llm_fit_score)}%`
                        : "Deterministic"
                    }
                  />
                </div>
              ) : (
                <div className="space-y-2.5">
                  <SignalBar
                    label="Resume parsed"
                    value={activeResumeFilename ? 100 : 0}
                    displayText={activeResumeFilename ? "Ready" : "Pending"}
                  />
                  <SignalBar
                    label="Profile confirmed"
                    value={hasConfirmedProfile ? 100 : hasDraftProfile ? 50 : 0}
                    displayText={hasConfirmedProfile ? "Active" : hasDraftProfile ? "Draft" : "Pending"}
                  />
                </div>
              )}
            </div>

            <div className="space-y-2.5 border-t border-[#183F60]/12 pt-3 dark:border-[#b9e3df]/15">
              <div className="text-[11px] font-semibold uppercase tracking-[0.06em] text-text-muted">
                Quick filters
              </div>
              <div className="flex flex-wrap gap-1.5">
                <button
                  type="button"
                  onClick={() =>
                    applyFilterUpdate({
                      opp: opportunityFilter === "internship" ? "all" : "internship",
                    })
                  }
                  className={cn(
                    "cursor-pointer rounded-full px-3 py-1 text-[11px] font-medium transition-colors",
                    opportunityFilter === "internship"
                      ? "bg-[#183F60] text-[#eaf4e6] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
                      : "bg-[#ffffff]/90 text-[#183F60] hover:bg-[#ffffff] dark:bg-[#0b1c2c]/60 dark:text-[#eaf4e6]",
                  )}
                >
                  Internships only
                </button>
                <button
                  type="button"
                  onClick={() =>
                    applyFilterUpdate({
                      pri: priorityFilter === "apply_soon" ? "all" : "apply_soon",
                    })
                  }
                  className={cn(
                    "cursor-pointer rounded-full px-3 py-1 text-[11px] font-medium transition-colors",
                    priorityFilter === "apply_soon"
                      ? "bg-[#183F60] text-[#eaf4e6] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
                      : "bg-[#ffffff]/90 text-[#183F60] hover:bg-[#ffffff] dark:bg-[#0b1c2c]/60 dark:text-[#eaf4e6]",
                  )}
                >
                  Apply soon
                </button>
                <button
                  type="button"
                  onClick={() => applyFilterUpdate({ minScore: minScoreFilter === 75 ? null : 75 })}
                  className={cn(
                    "cursor-pointer rounded-full px-3 py-1 text-[11px] font-medium transition-colors",
                    minScoreFilter === 75
                      ? "bg-[#183F60] text-[#eaf4e6] dark:bg-[#65bed0] dark:text-[#0b1c2c]"
                      : "bg-[#ffffff]/90 text-[#183F60] hover:bg-[#ffffff] dark:bg-[#0b1c2c]/60 dark:text-[#eaf4e6]",
                  )}
                >
                  Score 75+
                </button>
              </div>
            </div>
          </section>
        </aside>
      </div>
    </div>
  );
}
