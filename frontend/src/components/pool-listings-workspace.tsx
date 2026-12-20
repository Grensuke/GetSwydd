"use client";

import {
  AlertCircle,
  ArrowRight,
  ArrowUpRight,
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
import { type CSSProperties, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { CompanyAvatar } from "@/components/company-avatar";
import { EmptyState } from "@/components/empty-state";
import Grainient from "@/components/grainient";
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
import { formatApiError } from "@/lib/i18n/errors";
import {
  formatCompensation,
  formatDeadlineInfo,
  formatLocationLabel,
  formatPriorityMeta,
  formatTimestampIst,
  getSafeExternalUrl,
} from "@/lib/job-format";
import { cn } from "@/lib/utils";

export interface PoolListingsWorkspaceProps {
  hasConfirmedProfile: boolean;
  hasDraftProfile: boolean;
  initialMatches: MatchListResponse | null;
  initialSelectedJobId?: string | null;
  initialErrorMessage?: string | null;
}

const GRAINIENT_COLORS = ["#ffffff", "#b9e3df", "#65bed0", "#277ea3", "#183f60"];

const TERMINAL_RUN_STATUSES = new Set<MatchRunPublic["status"]>([
  "success",
  "partial_success",
  "failed",
  "skipped_locked",
]);

export function PoolListingsWorkspace({
  hasConfirmedProfile,
  hasDraftProfile,
  initialMatches,
  initialSelectedJobId = null,
  initialErrorMessage = null,
}: PoolListingsWorkspaceProps) {
  const t = useTranslations("matches");
  const tDash = useTranslations("dashboard");
  const tCommon = useTranslations("common");
  const tErr = useTranslations("errors");
  const locale = useLocale();
  const [feed, setFeed] = useState<MatchListResponse | null>(initialMatches);
  const [loadingFeed, setLoadingFeed] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [feedError, setFeedError] = useState<string | null>(initialErrorMessage);

  const [opportunityFilter, setOpportunityFilter] = useState<"all" | "internship" | "job">("all");
  const [priorityFilter, setPriorityFilter] = useState<"all" | ApplyPriority>("all");
  const [minScoreFilter, setMinScoreFilter] = useState<number | null>(null);
  const [searchQuery, setSearchQuery] = useState("");

  const [selectedJobId, setSelectedJobId] = useState<string | null>(() => {
    if (
      initialSelectedJobId &&
      initialMatches?.items.some((x) => x.job_id === initialSelectedJobId)
    ) {
      return initialSelectedJobId;
    }
    return initialMatches?.items[0]?.job_id ?? null;
  });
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
      if (pollTimerRef.current) clearTimeout(pollTimerRef.current);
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

      if (opts?.append) setLoadingMore(true);
      else {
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
      if (opts?.append) setLoadingMore(false);
      else setLoadingFeed(false);

      if (error || !response.ok || !data) {
        const parsed = extractApiError(error, response.status);
        setFeedError(tErr(formatApiError(parsed.code, response.status)));
        return;
      }

      setFeed((prev) => {
        if (opts?.append && prev) {
          const existingIds = new Set(prev.items.map((x) => x.job_id));
          const appended = data.items.filter((x) => !existingIds.has(x.job_id));
          return { ...data, items: [...prev.items, ...appended] };
        }
        return data;
      });
      if (data.latest_run) setRefreshRun(data.latest_run);
      if (!opts?.append) {
        setSelectedJobId((prevSel) =>
          prevSel && data.items.some((x) => x.job_id === prevSel)
            ? prevSel
            : (data.items[0]?.job_id ?? null),
        );
      }
    },
    [opportunityFilter, priorityFilter, minScoreFilter],
  );

  useEffect(() => {
    if (!selectedJobId || detailByJobId[selectedJobId]) return;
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
          const parsed = extractApiError(error, response.status);
          setDetailError(tErr(formatApiError(parsed.code, response.status)));
          return;
        }
        setDetailByJobId((prev) => ({ ...prev, [jobId]: data }));
      } catch {
        if (cancelled || !isMountedRef.current) return;
        setDetailLoadingId(null);
        setDetailError(t("detailLoadError"));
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
          toast.error(tDash("refreshFailedToast"), {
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
            toast.error(data.error_message || tDash("refreshFailedFallback"), {
              id: "match-refresh",
            });
          } else if (data.status === "skipped_locked") {
            toast.success(tDash("refreshRunningToast"), {
              id: "match-refresh",
            });
          } else {
            toast.success(
              data.llm_unavailable_reason
                ? tDash("refreshUpdatedDegraded", {
                    count: data.passed_filter,
                    reason: data.llm_unavailable_reason,
                  })
                : tDash("refreshDoneToast", { count: data.passed_filter }),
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
      const parsed = extractApiError(error, response.status);
      toast.error(tErr(formatApiError(parsed.code, response.status)), { id: "match-refresh" });
      return;
    }

    toast.loading(tDash("refreshBackgroundToast"), { id: "match-refresh" });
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
        if (selectedJobId === jobId) setSelectedJobId(remaining[0]?.job_id ?? null);
        return { ...prev, items: remaining, total: Math.max(0, prev.total - 1) };
      });
      toast.success(t("toastDismissed"));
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

    if (nextStatus === "saved") toast.success(t("toastSaved"));
    else if (nextStatus === "applied") toast.success(t("toastApplied"));
    else toast.success(t("toastRemovedSaved"));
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
      if (selectedJobId === jobId) setSelectedJobId(remaining[0]?.job_id ?? null);
      return { ...prev, items: remaining, total: Math.max(0, prev.total - 1) };
    });
    setDetailByJobId((prev) => {
      const next = { ...prev };
      delete next[jobId];
      return next;
    });
    toast.success(t("toastCapturedDeleted"));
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
    if (detailByJobId[selectedItem.job_id]) return detailByJobId[selectedItem.job_id]!;
    return {
      job: selectedItem.job,
      description_text: "",
      eligibility_json: {},
      user_status: selectedItem.user_status,
      match: selectedItem,
    };
  }, [selectedItem, detailByJobId]);

  const lastRunStamp = formatTimestampIst(refreshRun?.finished_at ?? refreshRun?.started_at, locale);
  const featuredDeadline = selectedItem
    ? formatDeadlineInfo(selectedItem.job.deadline, selectedItem.job.deadline_source, undefined, locale)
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
    <section
      aria-label={t("workspaceAria")}
      className="relative isolate flex flex-col gap-4 overflow-hidden rounded-[var(--dash-radius)] border border-border/80 bg-surface p-[var(--dash-pad)] shadow-[var(--shadow-float)] md:h-full md:min-h-0"
    >
      {/* Grainient WebGL2 backdrop inheriting panel radius (matches Dashboard) */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 z-0 overflow-hidden rounded-[inherit]"
      >
        <Grainient
          colors={GRAINIENT_COLORS}
          angle={214}
          flow={2}
          silk={0.63}
          grainAmount={0.08}
          speed={3}
          contrast={1.06}
          stir={1.45}
          dpr={1}
          clickSwirl={false}
        />
      </div>

      <header className="relative z-10 flex shrink-0 flex-col gap-3 md:flex-row md:items-end md:justify-between">
        <div className="flex items-end gap-4 sm:gap-5">
          <div className="flex flex-col">
            <span className="text-[12px] font-medium text-white/90 sm:text-[13px]">
              {t("eyebrow")}
            </span>
            <div
              data-testid="pool-listings-hero-count"
              className="font-display-ext mt-1 text-[clamp(52px,13vw,76px)] leading-[0.82] tracking-[-0.03em] text-white tabular-nums md:text-[clamp(64px,min(10.5vh,8vw),108px)]"
              style={{ textShadow: "0 6px 40px rgb(4 18 32 / 0.32)" }}
            >
              <span
                role="img"
                aria-label={String(feed?.total ?? 0)}
                className="css-counter inline-block tabular-nums"
                style={{ "--target": Math.max(0, Math.round(feed?.total ?? 0)) } as CSSProperties}
              />
            </div>
          </div>

          <div className="pb-1">
            <h1
              tabIndex={-1}
              className="font-display-ext text-[clamp(22px,2.8vw,32px)] font-bold leading-none tracking-[-0.02em] text-[#ffffff] focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-white"
            >
              {t("pageTitle")}
            </h1>
            {lastRunStamp ? (
              <p className="mt-1.5 text-[12px] font-medium text-white/85">
                {t("updatedStamp", { stamp: lastRunStamp })}
              </p>
            ) : null}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <div className="glass flex h-11 items-center gap-2 rounded-full pl-3.5 pr-2 transition-[border-color,box-shadow] duration-200 focus-within:border-white/60 focus-within:shadow-[0_0_0_3px_rgba(255,255,255,0.22),0_18px_36px_-10px_rgba(4,18,32,0.55)]">
            <Search className="h-4 w-4 shrink-0 text-white/90" strokeWidth={2} aria-hidden="true" />
            <label htmlFor="quick-match-search" className="sr-only">
              {t("searchFilterLabel")}
            </label>
            <input
              id="quick-match-search"
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder={t("searchFilterPlaceholder")}
              className="w-[175px] appearance-none bg-transparent text-[13px] text-white placeholder:text-white/75 focus:outline-none sm:w-[220px] [&::-webkit-search-cancel-button]:hidden"
            />
            {searchQuery ? (
              <button
                type="button"
                aria-label={t("clearSearchLabel")}
                onClick={() => setSearchQuery("")}
                className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-white/15 text-white hover:bg-white/25"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            ) : null}
          </div>

          <Link href="/capture" className="glass-btn">
            <FilePlus2 className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
            <span>{tDash("addOpening")}</span>
          </Link>

          {hasConfirmedProfile ? (
            <button
              type="button"
              disabled={isRefreshing}
              onClick={handleStartRefresh}
              className="glass-btn glass-btn-primary"
            >
              {isRefreshing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" strokeWidth={2} aria-hidden="true" />
              ) : (
                <RefreshCw className="h-3.5 w-3.5" strokeWidth={2} aria-hidden="true" />
              )}
              <span>{isRefreshing ? tDash("refreshingMatches") : tDash("refreshMatches")}</span>
            </button>
          ) : (
            <Link
              href={hasDraftProfile ? "/profile" : "/onboarding"}
              className="glass-btn glass-btn-primary"
            >
              <span>{hasDraftProfile ? tDash("reviewConfirmProfile") : tDash("uploadResumeBtn")}</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          )}
        </div>
      </header>

      <div className="relative z-10 grid grid-cols-1 gap-4 md:min-h-0 md:flex-1 lg:grid-cols-12">
        {/* Ranked Pool List */}
        <section
          aria-label={t("rankedListAria")}
          className="relative isolate flex flex-col overflow-hidden rounded-[var(--tile-radius)] p-4 text-white lg:col-span-6 lg:h-full lg:min-h-0"
        >
          <div
            aria-hidden="true"
            className="glass pointer-events-none absolute inset-0 -z-10 rounded-[inherit]"
          />
          <div className="flex shrink-0 flex-col gap-2.5 border-b border-white/20 pb-3">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-[16px] font-semibold tracking-[-0.01em] text-white">
                {t("rankedHeading", { count: feed?.total ?? 0 })}
              </h2>
              {lastRunStamp ? (
                <span className="text-[11px] font-medium text-white/80">
                  {t("updatedStamp", { stamp: lastRunStamp })}
                </span>
              ) : null}
            </div>

            {hasConfirmedProfile ? (
              <div role="group" className="flex flex-wrap items-center gap-1.5" aria-label={t("filterGroupAria")}>
                <span className="sr-only">
                  <Filter className="h-3.5 w-3.5" aria-hidden="true" />
                  <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
                </span>
                {(
                  [
                    ["all", t("filterAll")],
                    ["internship", t("filterInternships")],
                    ["job", t("filterEntryRoles")],
                  ] as const
                ).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    onClick={() => applyFilterUpdate({ opp: value })}
                    className={cn(
                      "inline-flex min-h-[28px] cursor-pointer items-center rounded-full px-3 text-[11.5px] font-semibold transition-colors",
                      opportunityFilter === value
                        ? "bg-white text-[#0e2f4b] shadow-sm"
                        : "border border-white/25 bg-white/10 text-white/90 hover:bg-white/20",
                    )}
                  >
                    {label}
                  </button>
                ))}

                {(
                  [
                    ["apply_soon", t("filterApplySoon")],
                    ["good_fit", t("filterGoodFit")],
                  ] as const
                ).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    onClick={() =>
                      applyFilterUpdate({ pri: priorityFilter === value ? "all" : value })
                    }
                    className={cn(
                      "inline-flex min-h-[28px] cursor-pointer items-center rounded-full px-3 text-[11.5px] font-semibold transition-colors",
                      priorityFilter === value
                        ? "bg-white text-[#0e2f4b] shadow-sm"
                        : "border border-white/25 bg-white/10 text-white/90 hover:bg-white/20",
                    )}
                  >
                    {label}
                  </button>
                ))}

                {(
                  [
                    [null, t("filterAnyScore")],
                    [60, "60+"],
                    [75, "75+"],
                  ] as const
                ).map(([value, label]) => (
                  <button
                    key={String(value)}
                    type="button"
                    onClick={() => applyFilterUpdate({ minScore: value })}
                    className={cn(
                      "tabular-mono inline-flex min-h-[28px] cursor-pointer items-center rounded-full px-3 text-[11.5px] font-semibold transition-colors",
                      minScoreFilter === value
                        ? "bg-white text-[#0e2f4b] shadow-sm"
                        : "border border-white/25 bg-white/10 text-white/90 hover:bg-white/20",
                    )}
                  >
                    {label}
                  </button>
                ))}
              </div>
            ) : null}
          </div>

          <div className="mt-3 space-y-2.5 overscroll-contain [contain:layout_paint] [transform:translateZ(0)] [will-change:scroll-position] lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:pr-1">
            {feedError ? (
              <div
                role="alert"
                className="flex flex-col gap-3 rounded-[14px] border border-danger/30 bg-danger-soft p-3.5 text-[13px] text-danger-text sm:flex-row sm:items-center sm:justify-between"
              >
                <div className="flex items-start gap-2">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{feedError}</span>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => void fetchMatches({ offset: 0 })}
                >
                  {tCommon("tryAgain")}
                </Button>
              </div>
            ) : null}

            {loadingFeed ? (
              <div role="status" className="space-y-2.5" aria-label={t("loadingMatchesAria")}>
                {[1, 2, 3].map((i) => (
                  <div key={i} className="flex items-center gap-3 rounded-[14px] border border-border p-3">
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
                  title={hasActiveFilters ? t("emptyFilteredTitle") : t("emptyNoMatchesTitle")}
                  description={
                    hasActiveFilters ? t("emptyFilteredBody") : t("emptyNoMatchesBody")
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
                        {t("clearFilters")}
                      </Button>
                    ) : (
                      <Button
                        type="button"
                        variant="primary"
                        disabled={isRefreshing}
                        className="min-h-[40px]"
                        onClick={handleStartRefresh}
                      >
                        {tDash("refreshMatches")}
                      </Button>
                    )
                  }
                />
              ) : (
                <EmptyState
                  title={t("emptyNoProfileTitle")}
                  description={t("emptyNoProfileBody")}
                  action={
                    <Button asChild variant="outline" className="min-h-[40px]">
                      <Link href={hasDraftProfile ? "/profile" : "/onboarding"}>
                        {hasDraftProfile ? t("reviewDraftProfile") : tDash("uploadResumeBtn")}
                      </Link>
                    </Button>
                  }
                />
              )
            ) : null}

            {!loadingFeed && items.length > 0 ? (
              <div className="space-y-3">
                {tier1Items.length > 0 ? (
                  <div role="group" className="space-y-2" aria-label={t("aiReviewedGroupAria")}>
                    <div className="px-1 text-[11px] font-semibold uppercase tracking-[0.06em] text-white/90">
                      {t("tier1Heading", { count: tier1Items.length })}
                    </div>
                    {tier1Items.map((item) => (
                      <OpportunityCard
                        key={item.job_id}
                        item={item}
                        variant="schedule"
                        selected={selectedItem?.job_id === item.job_id}
                        busyStatus={Boolean(busyJobIds[item.job_id])}
                        onSelect={setSelectedJobId}
                        onStatusChange={handleStatusChange}
                      />
                    ))}
                  </div>
                ) : null}

                {tier2Items.length > 0 ? (
                  <div role="group" className="space-y-2 pt-1" aria-label={t("tier2GroupAria")}>
                    <div className="border-t border-white/20 px-1 pt-2.5 text-[11px] font-semibold uppercase tracking-[0.06em] text-white/80">
                      {t("tier2Heading", { count: tier2Items.length })}
                    </div>
                    {tier2Items.map((item) => (
                      <OpportunityCard
                        key={item.job_id}
                        item={item}
                        variant="schedule"
                        selected={selectedItem?.job_id === item.job_id}
                        busyStatus={Boolean(busyJobIds[item.job_id])}
                        onSelect={setSelectedJobId}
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
                        ? t("loadingMore")
                        : t("showMore", { count: feed.total - rawItems.length })}
                    </Button>
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        </section>

        {/* Job Description & Evidence Inspector */}
        <section
          aria-label={t("detailInspectorAria")}
          className="flex flex-col gap-3.5 lg:col-span-6 lg:h-full lg:min-h-0"
        >
          {hasConfirmedProfile && selectedItem ? (
            <div className="glass shrink-0 rounded-[var(--tile-radius)] p-4 text-white">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-full border border-white/25 bg-white/15 px-2.5 py-0.5 text-[11.5px] font-medium text-white">
                  <Clock className="h-3 w-3 text-white" aria-hidden="true" />
                  <span>
                    {featuredPriority ? t(featuredPriority.key) : ""}
                    {featuredDeadline?.formattedDate ? ` · ${featuredDeadline.formattedDate}` : ""}
                  </span>
                </span>

                <div className="flex flex-wrap items-center gap-1">
                  {feed?.scoring_mode === "skill_only" ? (
                    <Badge variant="neutral">{t("skillOnlyScoring")}</Badge>
                  ) : null}
                  <span className="inline-flex items-center gap-1 rounded-full border border-white/25 bg-white/15 px-2.5 py-0.5 text-[11.5px] font-medium text-white">
                    <Sparkles className="h-3 w-3 text-white" aria-hidden="true" />
                    <span>{selectedItem.llm_reranked ? tDash("aiReviewed") : t("scoreMatch")}</span>
                  </span>
                </div>
              </div>

              <div className="mt-3 flex items-start gap-3">
                <CompanyAvatar company={selectedItem.job.company} size="md" />
                <div className="min-w-0 flex-1">
                  <h2 lang="en" className="line-clamp-2 text-[17px] font-semibold leading-snug tracking-[-0.02em] text-white sm:text-[18px]">
                    {selectedItem.job.title}
                  </h2>
                  <div className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[12px] text-white/85">
                    <span lang="en" className="font-medium text-white">{selectedItem.job.company}</span>
                    <span className="inline-flex items-center gap-1">
                      <MapPin className="h-3 w-3" aria-hidden="true" />
                      <span>
                        {formatLocationLabel(selectedItem.job, {
                          remoteSuffix: t("remoteSuffix"),
                          remoteIndia: t("remoteIndia"),
                          defaultCountry: t("indiaDefault"),
                        })}
                      </span>
                    </span>
                    <span className="tabular-mono font-medium text-white">
                      {formatCompensation(selectedItem.job, locale, {
                        unstated: t("compensationUnstated"),
                        estSuffix: t("estSuffix"),
                        perMonth: t("perMonthSuffix"),
                        perYear: t("perYearSuffix"),
                        lpaSuffix: t("lpaSuffix"),
                      })}
                    </span>
                  </div>
                </div>
              </div>

              <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="tabular-mono rounded-full bg-white px-2.5 py-0.5 text-[11.5px] font-semibold text-[#0e2f4b]">
                    {Math.round(selectedItem.final_score)}%
                  </span>
                  {(selectedItem.matched_skills ?? []).slice(0, 2).map((skill) => (
                    <SkillChip key={`hero-skill-${skill}`} name={skill} variant="matched" />
                  ))}
                </div>

                <div className="flex shrink-0 flex-wrap items-center gap-2">
                  <Link href={`/jobs/${selectedItem.job_id}`} className="glass-btn min-h-[34px] px-3 py-1 text-[12px]">
                    <span>{t("openBriefTailor")}</span>
                    <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </Link>
                  {featuredApplyHref ? (
                    <a
                      href={featuredApplyHref}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="glass-btn glass-btn-primary min-h-[34px] px-3.5 py-1 text-[12px]"
                    >
                      <span>{tCommon("applyDirectly")}</span>
                      <ExternalLink className="h-3 w-3" aria-hidden="true" />
                    </a>
                  ) : null}
                </div>
              </div>
            </div>
          ) : (
            <div className="glass rounded-[var(--tile-radius)] p-5 text-white">
              <div className="flex items-center gap-2 text-[13px] font-medium text-white/90">
                <Target className="h-4 w-4 text-white" aria-hidden="true" />
                <span>{t("selectOpeningHint")}</span>
              </div>
            </div>
          )}

          <div className="overscroll-contain [contain:layout_paint] [transform:translateZ(0)] lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:pr-1">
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
                glass
                onStatusChange={handleStatusChange}
                onDeleteCaptured={handleDeleteCaptured}
              />
            ) : null}
          </div>
        </section>
      </div>
    </section>
  );
}
