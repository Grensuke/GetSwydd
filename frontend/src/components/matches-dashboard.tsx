"use client";

import gsap from "gsap";
import {
  AlertCircle,
  ArrowRight,
  ArrowUpRight,
  Bell,
  Briefcase,
  FilePlus2,
  FileUp,
  Loader2,
  RefreshCw,
  Search,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import {
  type CSSProperties,
  type FormEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { toast } from "sonner";

import { NOTIFICATIONS_UNREAD_EVENT } from "@/components/app-shell";
import { Grainient } from "@/components/grainient";
import {
  apiClient,
  extractApiError,
  type MatchListResponse,
  type MatchRunPublic,
} from "@/lib/api-client";
import { formatApiError } from "@/lib/i18n/errors";
import { formatPriorityMeta, formatTimestampIst } from "@/lib/job-format";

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

const GRAINIENT_COLORS = ["#ffffff", "#b9e3df", "#65bed0", "#277ea3", "#183f60"];

function getTimeGreetingPeriod(): "morning" | "afternoon" | "evening" {
  const hour = new Date().getHours();
  if (hour < 12) return "morning";
  if (hour < 17) return "afternoon";
  return "evening";
}

function subscribeNoop(): () => void {
  return () => {};
}

function CssCounter({ value, ariaLabel }: { value: number; ariaLabel?: string }) {
  const normalized = Math.max(0, Math.round(Number.isFinite(value) ? value : 0));
  return (
    <span
      role="img"
      aria-label={ariaLabel ?? String(normalized)}
      className="css-counter inline-block tabular-nums"
      style={{ "--target": normalized } as CSSProperties}
    />
  );
}

function HeroStat({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="px-4 py-2.5 sm:px-5 sm:py-2.5 sm:first:pl-6 sm:last:pr-6">
      <p className="text-[12px] font-medium text-white/90">{label}</p>
      <div className="font-display-ext num-stat mt-1 text-white">{children}</div>
    </div>
  );
}

interface BentoTileProps {
  href: string;
  title: string;
  sublabel: string;
  icon: ReactNode;
  badge?: string | null;
  className?: string;
}

function BentoTile({ href, title, sublabel, icon, badge, className = "" }: BentoTileProps) {
  return (
    <Link
      href={href}
      data-gsap-bento-card
      className={`glass group flex min-h-[96px] flex-col justify-between rounded-[var(--tile-radius)] p-3.5 text-white transition-[transform,background-color,border-color] duration-200 hover:border-white/40 hover:bg-white/[0.12] motion-safe:hover:-translate-y-0.5 motion-safe:active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white focus-visible:ring-offset-2 focus-visible:ring-offset-[#183f60] [@media(min-height:800px)]:sm:p-4 [@media(min-height:800px)]:xl:p-5 ${className}`}
    >
      <div className="flex items-start justify-between gap-3">
        <span className="relative inline-flex h-[52px] w-[52px] shrink-0 items-center justify-center rounded-full border border-white/25 bg-white/10 text-white">
          {icon}
          {badge ? (
            <span
              aria-hidden="true"
              className="tabular-nums absolute -right-1 -top-1 inline-flex min-w-[20px] items-center justify-center rounded-full bg-white px-1.5 py-0.5 font-mono text-[11px] font-bold leading-none text-[#0e2f4b]"
            >
              {badge}
            </span>
          ) : null}
        </span>
      </div>

      <div className="mt-1.5 flex items-end justify-between gap-3 sm:mt-2">
        <div className="min-w-0 flex-1">
          <span
            className="font-display-ext block truncate text-[clamp(19px,min(2.4vw,3.1vh),34px)] leading-tight tracking-[-0.02em] text-white"
            style={{ fontWeight: 700 }}
          >
            {title}
          </span>
          <span className="mt-0.5 block truncate text-[13.5px] font-medium text-white/90">
            {sublabel}
          </span>
        </div>

        <span
          aria-hidden="true"
          className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-white/25 bg-white/10 text-white transition-colors duration-200 group-hover:border-white/45 group-hover:bg-white/20"
        >
          <ArrowUpRight
            className="h-4 w-4 transition-transform duration-200 motion-safe:group-hover:-translate-y-[3px] motion-safe:group-hover:translate-x-[3px]"
            strokeWidth={2}
          />
        </span>
      </div>
    </Link>
  );
}

export function MatchesDashboard({
  firstName,
  hasConfirmedProfile,
  hasDraftProfile,
  activeResumeFilename,
  initialMatches,
  initialErrorMessage = null,
}: MatchesDashboardProps) {
  const t = useTranslations("dashboard");
  const tSearch = useTranslations("search");
  const tCommon = useTranslations("common");
  const tErr = useTranslations("errors");
  const locale = useLocale();
  const router = useRouter();
  const greetingPeriod = useSyncExternalStore(
    subscribeNoop,
    getTimeGreetingPeriod,
    () => "morning" as const,
  );
  const greeting =
    greetingPeriod === "morning"
      ? t("greetingMorning")
      : greetingPeriod === "afternoon"
        ? t("greetingAfternoon")
        : t("greetingEvening");
  const [feed, setFeed] = useState<MatchListResponse | null>(initialMatches);
  const [feedError, setFeedError] = useState<string | null>(initialErrorMessage);
  const [searchQuery, setSearchQuery] = useState("");
  const [unreadCount, setUnreadCount] = useState<number | null>(null);

  const [refreshRun, setRefreshRun] = useState<MatchRunPublic | null>(
    () => initialMatches?.latest_run ?? null,
  );
  const [isRefreshing, setIsRefreshing] = useState<boolean>(() => {
    const status = initialMatches?.latest_run?.status;
    return status === "queued" || status === "running";
  });

  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const isMountedRef = useRef(true);
  const heroContainerRef = useRef<HTMLDivElement | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      if (pollTimerRef.current) {
        clearTimeout(pollTimerRef.current);
      }
    };
  }, []);

  // Read existing AppShell sidebar-unread-badge without issuing any new network request
  useEffect(() => {
    function syncBadgeFromDom() {
      const badgeEl = document.querySelector('[data-testid="sidebar-unread-badge"]');
      if (!badgeEl) {
        setUnreadCount(null);
        return;
      }
      const parsed = Number.parseInt((badgeEl.textContent ?? "").trim(), 10);
      if (Number.isFinite(parsed) && parsed >= 0) {
        setUnreadCount(parsed);
      }
    }

    syncBadgeFromDom();

    function handleUnreadEvent(ev: Event) {
      const custom = ev as CustomEvent<number>;
      if (typeof custom.detail === "number" && custom.detail >= 0) {
        setUnreadCount(custom.detail);
      }
    }

    const sidebar = document.querySelector("aside");
    const observer = sidebar ? new MutationObserver(() => syncBadgeFromDom()) : null;
    if (sidebar && observer) {
      observer.observe(sidebar, { childList: true, subtree: true, characterData: true });
    }

    window.addEventListener(NOTIFICATIONS_UNREAD_EVENT, handleUnreadEvent);
    return () => {
      observer?.disconnect();
      window.removeEventListener(NOTIFICATIONS_UNREAD_EVENT, handleUnreadEvent);
    };
  }, []);

  // Global "/" shortcut to focus the search bar when no editable element is focused
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) {
        return;
      }
      const target = event.target as HTMLElement | null;
      const tag = target?.tagName;
      if (
        tag === "INPUT" ||
        tag === "TEXTAREA" ||
        tag === "SELECT" ||
        target?.isContentEditable
      ) {
        return;
      }
      event.preventDefault();
      searchInputRef.current?.focus();
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const fetchMatches = useCallback(async () => {
    setFeedError(null);

    const { data, error, response } = await apiClient.GET("/api/v1/matches", {
      params: {
        query: {
          limit: 20,
          offset: 0,
        },
      },
    });

    if (!isMountedRef.current) return;

    if (error || !response.ok || !data) {
      const parsed = extractApiError(error, response.status);
      setFeedError(tErr(formatApiError(parsed.code, response.status)));
      return;
    }

    setFeed(data);
    if (data.latest_run) {
      setRefreshRun(data.latest_run);
    }
  }, [tErr]);

  const waitAndPollRun = useCallback(
    async (runId: string) => {
      while (isMountedRef.current) {
        const { data, error, response } = await apiClient.GET("/api/v1/matches/refresh/{run_id}", {
          params: { path: { run_id: runId } },
        });
        if (!isMountedRef.current) return;

        if (error || !response.ok || !data) {
          setIsRefreshing(false);
          toast.error(t("refreshFailedToast"), {
            id: "match-refresh",
          });
          return;
        }

        setRefreshRun(data);
        if (TERMINAL_RUN_STATUSES.has(data.status)) {
          setIsRefreshing(false);
          await fetchMatches();
          if (data.status === "failed") {
            toast.error(data.error_message || t("refreshFailedFallback"), {
              id: "match-refresh",
            });
          } else if (data.status === "skipped_locked") {
            toast.success(t("refreshRunningToast"), {
              id: "match-refresh",
            });
          } else {
            toast.success(
              data.llm_unavailable_reason
                ? t("refreshUpdatedDegraded", {
                    count: data.passed_filter,
                    reason: data.llm_unavailable_reason,
                  })
                : t("refreshDoneToast", { count: data.passed_filter }),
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
    [fetchMatches, t],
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

    toast.loading(t("refreshBackgroundToast"), { id: "match-refresh" });
    await waitAndPollRun(data.run_id);
  }

  function handleSearchSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = searchQuery.trim();
    if (!trimmed) return;
    router.push(`/search?q=${encodeURIComponent(trimmed)}`);
  }

  const rawItems = useMemo(() => feed?.items ?? [], [feed]);

  const allPoolCount = feed?.total ?? 0;
  const aiReviewedCount = useMemo(
    () => rawItems.filter((x) => x.llm_reranked).length,
    [rawItems],
  );
  const applySoonCount = useMemo(
    () =>
      rawItems.filter(
        (x) =>
          formatPriorityMeta(x.priority, x.job.deadline, x.job.deadline_source).label ===
          "Apply soon",
      ).length,
    [rawItems],
  );
  const topScore = useMemo(() => {
    if (rawItems.length === 0) return null;
    return Math.round(Math.max(...rawItems.map((x) => x.final_score)));
  }, [rawItems]);
  const savedCount = useMemo(
    () => rawItems.filter((x) => x.user_status === "saved" || x.user_status === "applied").length,
    [rawItems],
  );

  const lastRunStamp = formatTimestampIst(refreshRun?.finished_at ?? refreshRun?.started_at, locale);

  // Subtle non-counter entrance for greeting & bento tiles
  useEffect(() => {
    const root = heroContainerRef.current;
    if (!root) return;
    const mm = gsap.matchMedia();

    mm.add("(prefers-reduced-motion: no-preference)", () => {
      const ctx = gsap.context(() => {
        const textTargets = root.querySelectorAll<HTMLElement>("[data-gsap-hero-text]");
        if (textTargets.length > 0) {
          gsap.fromTo(
            textTargets,
            { opacity: 0, y: 12 },
            {
              opacity: 1,
              y: 0,
              duration: 0.45,
              stagger: 0.07,
              ease: "power3.out",
            },
          );
        }

        const cardTargets = root.querySelectorAll<HTMLElement>("[data-gsap-bento-card]");
        if (cardTargets.length > 0) {
          gsap.fromTo(
            cardTargets,
            { opacity: 0, y: 14 },
            {
              opacity: 1,
              y: 0,
              duration: 0.45,
              stagger: 0.06,
              delay: 0.1,
              ease: "power2.out",
            },
          );
        }
      }, root);

      return () => ctx.revert();
    });

    return () => mm.revert();
  }, []);

  const alertsSublabel =
    unreadCount !== null && unreadCount > 0
      ? t("tileAlertsUnread", { count: unreadCount })
      : t("tileAlertsDefault");
  const alertsBadge =
    unreadCount !== null && unreadCount > 0 ? (unreadCount > 99 ? "99+" : String(unreadCount)) : null;

  return (
    <section
      ref={heroContainerRef}
      aria-label={t("poolOverviewAria")}
      className="relative isolate flex flex-col justify-between gap-2.5 overflow-hidden rounded-[var(--dash-radius)] border border-border/80 bg-surface p-[var(--dash-pad)] shadow-[var(--shadow-float)] md:h-full md:min-h-0"
    >
      {/* Grainient WebGL2 shader inheriting panel radius cleanly without edge halo */}
      <div className="absolute inset-0 z-0 overflow-hidden rounded-[inherit]">
        <Grainient
          colors={GRAINIENT_COLORS}
          angle={214}
          flow={2}
          silk={0.63}
          grainAmount={0.08}
          speed={3}
          contrast={1.06}
          stir={1.45}
          clickSwirl={false}
        />
      </div>

      {/* TOP: Search bar (first in DOM tab order) + Hero number + Stat strip + Greeting & Pills */}
      <div className="relative z-10 flex shrink-0 flex-col gap-2">
        <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[1fr_auto] lg:gap-6">
          {/* Natural-language search bar matching Search Opportunities */}
          <form
            role="search"
            onSubmit={handleSearchSubmit}
            className="glass flex h-12 w-full items-center gap-2 rounded-full pl-4 pr-1.5 transition-[border-color,box-shadow] duration-200 focus-within:border-white/60 focus-within:shadow-[0_0_0_3px_rgba(255,255,255,0.22),0_18px_36px_-10px_rgba(4,18,32,0.55)] lg:col-start-2 lg:row-start-1 lg:w-[410px] lg:max-w-full lg:justify-self-end"
          >
            <label htmlFor="dashboard-pool-search" className="sr-only">
              {tSearch("searchFormLabel")}
            </label>
            <Search className="h-4 w-4 shrink-0 text-white/90" strokeWidth={2} aria-hidden="true" />
            <input
              ref={searchInputRef}
              id="dashboard-pool-search"
              type="search"
              value={searchQuery}
              onChange={(event) => setSearchQuery(event.target.value)}
              placeholder={tSearch("searchInputPlaceholder")}
              maxLength={400}
              className="w-full min-w-0 appearance-none bg-transparent text-[13.5px] text-white placeholder:text-white/80 focus:outline-none [&::-webkit-search-cancel-button]:hidden"
            />
            <button
              type="submit"
              disabled={!searchQuery.trim()}
              className="glass-btn glass-btn-primary min-h-[34px] shrink-0 px-3.5 py-1 text-[12px]"
            >
              {tSearch("searchSubmitButton")}
            </button>
          </form>

          {/* Hero number + Stat strip */}
          <div className="flex min-w-0 flex-col gap-4 lg:col-start-1 lg:row-start-1 xl:flex-row xl:flex-wrap xl:items-end xl:gap-8">
            <div className="shrink-0">
              <p className="text-[13px] font-medium text-white/90">{t("allPoolMatches")}</p>
              <div
                data-testid="hero-all-pool-matches"
                className="font-display-ext num-hero mt-1.5 text-white"
              >
                <CssCounter value={allPoolCount} ariaLabel={String(allPoolCount)} />
              </div>
            </div>

            <div className="glass grid w-fit max-w-full grid-cols-2 rounded-[var(--tile-radius)] sm:flex sm:items-stretch sm:divide-x sm:divide-white/15">
              <HeroStat label={t("aiReviewed")}>
                <CssCounter value={aiReviewedCount} ariaLabel={String(aiReviewedCount)} />
              </HeroStat>
              <HeroStat label={t("applySoon")}>
                <CssCounter value={applySoonCount} ariaLabel={String(applySoonCount)} />
              </HeroStat>
              <HeroStat label={t("topFit")}>
                {topScore !== null ? (
                  <span className="inline-flex items-baseline">
                    <CssCounter value={topScore} ariaLabel={`${topScore}%`} />
                    <span aria-hidden="true" className="ml-0.5 text-[0.55em]">
                      %
                    </span>
                  </span>
                ) : (
                  <span aria-label={t("noTopFit")}>-</span>
                )}
              </HeroStat>
              <HeroStat label={t("saved")}>
                <CssCounter value={savedCount} ariaLabel={String(savedCount)} />
              </HeroStat>
            </div>
          </div>
        </div>

        {/* Greeting & Pills */}
        <div className="space-y-2">
          <div>
            <h1
              tabIndex={-1}
              data-gsap-hero-text
              className="font-display-ext text-[22px] leading-tight tracking-[-0.02em] text-[#ffffff] focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-white sm:text-[28px]"
              style={{ fontWeight: 700 }}
            >
              {greeting}, <span lang="en">{firstName}</span>
            </h1>
            <p data-gsap-hero-text className="mt-1 text-[13.5px] text-white/90 sm:text-[14px]">
              {hasConfirmedProfile
                ? `${t("subtitleConfirmed", { count: allPoolCount })}${lastRunStamp ? t("subtitleUpdatedSuffix", { stamp: lastRunStamp }) : "."}`
                : hasDraftProfile
                  ? t("subtitleDraft")
                  : t("subtitleUpload")}
            </p>
          </div>

          <div data-gsap-hero-text className="flex flex-wrap items-center gap-3">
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
                <span>{isRefreshing ? t("refreshingMatches") : t("refreshMatches")}</span>
              </button>
            ) : (
              <Link
                href={hasDraftProfile ? "/profile" : "/onboarding"}
                className="glass-btn glass-btn-primary"
              >
                <span>{hasDraftProfile ? t("reviewConfirmProfile") : t("uploadResumeBtn")}</span>
                <ArrowRight className="h-3.5 w-3.5" strokeWidth={2} aria-hidden="true" />
              </Link>
            )}

            <Link href="/capture" className="glass-btn">
              <FilePlus2 className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
              <span>{t("addOpening")}</span>
            </Link>
          </div>
        </div>
      </div>

      {/* BOTTOM: Optional compact error banner + 3 Big-Button Bento Tiles */}
      <div className="relative z-10 flex flex-col gap-3 md:min-h-0 md:flex-1 md:justify-end">
        {feedError ? (
          <div
            role="alert"
            className="glass flex flex-col gap-2.5 rounded-[var(--tile-radius)] px-4 py-2.5 text-[13px] text-white sm:flex-row sm:items-center sm:justify-between"
          >
            <div className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0 text-red-200" aria-hidden="true" />
              <span>{feedError}</span>
            </div>
            <button type="button" onClick={() => void fetchMatches()} className="glass-btn shrink-0">
              {tCommon("tryAgain")}
            </button>
          </div>
        ) : null}

        <div className="grid grid-cols-1 gap-4 md:h-full md:max-h-[min(39vh,420px)] md:min-h-[208px] md:grid-cols-12 md:grid-rows-2">
          <BentoTile
            href="/matches"
            title={t("tileJobsTitle")}
            sublabel={t("tileJobsSub", { count: allPoolCount })}
            icon={<Briefcase className="h-6 w-6" strokeWidth={1.75} aria-hidden="true" />}
            className="md:col-span-7 md:row-span-2"
          />

          <BentoTile
            href="/notifications"
            title={t("tileAlertsTitle")}
            sublabel={alertsSublabel}
            badge={alertsBadge}
            icon={<Bell className="h-6 w-6" strokeWidth={1.75} aria-hidden="true" />}
            className="md:col-span-5"
          />

          <BentoTile
            href="/onboarding"
            title={t("tileUploadTitle")}
            sublabel={
              activeResumeFilename
                ? t("tileUploadCurrent", { filename: activeResumeFilename })
                : t("tileUploadEmpty")
            }
            icon={<FileUp className="h-6 w-6" strokeWidth={1.75} aria-hidden="true" />}
            className="md:col-span-5"
          />
        </div>
      </div>
    </section>
  );
}
