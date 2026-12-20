"use client";

import {
  AlertCircle,
  BarChart3,
  BookOpenCheck,
  Clock,
  ExternalLink,
  Kanban,
  RefreshCw,
  X,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { InterviewPrepPanel } from "@/components/interview-prep-panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  apiClient,
  extractApiError,
  type ApplicationStage,
  type TrackerAnalyticsResponse,
  type TrackerBoardResponse,
  type TrackerCardPublic,
} from "@/lib/api-client";
import { formatApiError } from "@/lib/i18n/errors";
import { formatLocalizedDate } from "@/lib/i18n/format";
import { TRACKER_STAGE_ORDER } from "@/lib/i18n/tracker-strings";
import { getSafeExternalUrl } from "@/lib/job-format";
import { cn } from "@/lib/utils";

const STAGE_KEY: Record<ApplicationStage, "stageSaved" | "stageApplied" | "stageInterview" | "stageOffer" | "stageRejected"> = {
  saved: "stageSaved",
  applied: "stageApplied",
  interview: "stageInterview",
  offer: "stageOffer",
  rejected: "stageRejected",
};

function buildColumns(board: TrackerBoardResponse | null, t: ReturnType<typeof useTranslations<"tracker">>) {
  const counts = new Map<ApplicationStage, number>();
  for (const col of board?.columns ?? []) {
    counts.set(col.stage, col.count);
  }
  const cards = board?.cards ?? [];
  return TRACKER_STAGE_ORDER.map((stage) => {
    const columnCards = cards.filter((c) => c.stage === stage);
    return {
      stage,
      label: t(STAGE_KEY[stage]),
      count: counts.get(stage) ?? columnCards.length,
      cards: columnCards,
    };
  });
}

function recomputeBoardColumns(
  cards: TrackerCardPublic[],
  threshold: number,
  t: ReturnType<typeof useTranslations<"tracker">>,
): TrackerBoardResponse {
  return {
    no_reply_threshold_days: threshold,
    cards,
    columns: TRACKER_STAGE_ORDER.map((stage) => ({
      stage,
      label: t(STAGE_KEY[stage]),
      count: cards.filter((c) => c.stage === stage).length,
    })),
  };
}

export function TrackerWorkspace({
  initialBoard,
  initialAnalytics,
  initialErrorMessage = null,
}: {
  initialBoard: TrackerBoardResponse | null;
  initialAnalytics: TrackerAnalyticsResponse | null;
  initialErrorMessage?: string | null;
}) {
  const t = useTranslations("tracker");
  const tMatches = useTranslations("matches");
  const tErr = useTranslations("errors");
  const locale = useLocale();
  const [board, setBoard] = useState<TrackerBoardResponse | null>(initialBoard);
  const [analytics, setAnalytics] = useState<TrackerAnalyticsResponse | null>(initialAnalytics);
  const [errorMsg, setErrorMsg] = useState<string | null>(initialErrorMessage);
  const [reloading, setReloading] = useState(false);
  const [busyJobId, setBusyJobId] = useState<string | null>(null);
  const [draggedJobId, setDraggedJobId] = useState<string | null>(null);
  const [dropStage, setDropStage] = useState<ApplicationStage | null>(null);
  const [prepCard, setPrepCard] = useState<TrackerCardPublic | null>(null);

  const reloadAll = useCallback(async () => {
    setReloading(true);
    setErrorMsg(null);
    const [boardRes, analyticsRes] = await Promise.all([
      apiClient.GET("/api/v1/tracker"),
      apiClient.GET("/api/v1/tracker/analytics"),
    ]);
    setReloading(false);

    if (boardRes.error || !boardRes.response.ok || !boardRes.data) {
      const parsed = extractApiError(boardRes.error, boardRes.response.status);
      setErrorMsg(tErr(formatApiError(parsed.code, boardRes.response.status)));
      return;
    }
    setBoard(boardRes.data);
    if (analyticsRes.data && analyticsRes.response.ok) {
      setAnalytics(analyticsRes.data);
    }
  }, [tErr]);

  useEffect(() => {
    if (!prepCard) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setPrepCard(null);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [prepCard]);

  async function handleMoveStage(jobId: string, nextStage: ApplicationStage) {
    if (!board) return;
    const prevBoard = board;
    const current = board.cards.find((c) => c.job_id === jobId);
    if (!current || current.stage === nextStage) return;

    setBusyJobId(jobId);
    const optimisticCards = board.cards.map((card) =>
      card.job_id === jobId
        ? {
            ...card,
            stage: nextStage,
            no_reply_badge: nextStage === "applied" ? card.no_reply_badge : false,
          }
        : card,
    );
    setBoard(recomputeBoardColumns(optimisticCards, board.no_reply_threshold_days, t));

    const { data, error, response } = await apiClient.PATCH("/api/v1/tracker/{job_id}", {
      params: { path: { job_id: jobId } },
      body: { stage: nextStage, update_reminder: false },
    });
    setBusyJobId(null);

    if (error || !response.ok || !data) {
      setBoard(prevBoard);
      const parsed = extractApiError(error, response.status);
      toast.error(tErr(formatApiError(parsed.code, response.status)));
      return;
    }

    setBoard((curr) =>
      curr
        ? recomputeBoardColumns(
            curr.cards.map((c) => (c.job_id === jobId ? data : c)),
            curr.no_reply_threshold_days,
            t,
          )
        : curr,
    );
    const analyticsRes = await apiClient.GET("/api/v1/tracker/analytics");
    if (analyticsRes.data && analyticsRes.response.ok) {
      setAnalytics(analyticsRes.data);
    }
    toast.success(t("moveSuccess", { stage: t(STAGE_KEY[nextStage]) }));
  }

  async function handleReminderChange(jobId: string, rawValue: string) {
    if (!board) return;
    const prevBoard = board;
    const nextInterval = rawValue === "off" ? null : Number(rawValue);
    setBusyJobId(jobId);

    const { data, error, response } = await apiClient.PATCH("/api/v1/tracker/{job_id}", {
      params: { path: { job_id: jobId } },
      body: {
        reminder_interval_days: nextInterval,
        update_reminder: true,
      },
    });
    setBusyJobId(null);

    if (error || !response.ok || !data) {
      setBoard(prevBoard);
      const parsed = extractApiError(error, response.status);
      toast.error(tErr(formatApiError(parsed.code, response.status)));
      return;
    }

    setBoard((curr) =>
      curr
        ? recomputeBoardColumns(
            curr.cards.map((c) => (c.job_id === jobId ? data : c)),
            curr.no_reply_threshold_days,
            t,
          )
        : curr,
    );
    toast.success(t("reminderUpdated"));
  }

  const columns = buildColumns(board, t);
  const allCards = board?.cards ?? [];
  const noReplyCount = allCards.filter((c) => c.no_reply_badge).length;
  const appliedCount = allCards.filter((c) => c.stage === "applied").length;
  const interviewCount = allCards.filter((c) => c.stage === "interview").length;

  const reminderOptions = [
    { value: "off", label: t("reminderOff") },
    { value: "3", label: t("reminder3d") },
    { value: "7", label: t("reminder7d") },
    { value: "14", label: t("reminder14d") },
  ] as const;

  return (
    <div className="w-full space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 space-y-1.5">
          <h1 tabIndex={-1} className="flex items-center gap-2.5 text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px] focus:outline-none">
            <Kanban className="h-6 w-6 shrink-0 text-accent" strokeWidth={1.75} aria-hidden="true" />
            <span>{t("pageTitle")}</span>
          </h1>
          <p className="max-w-3xl text-[14px] text-text-muted sm:text-[16px]">
            {t("pageSubtitle")}
          </p>
        </div>

        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => void reloadAll()}
          disabled={reloading}
          className="min-h-[44px]"
        >
          <RefreshCw className={cn("h-4 w-4", reloading ? "animate-spin" : "")} aria-hidden="true" />
          <span>{t("reloadButton")}</span>
        </Button>
      </div>

      {/* Summary metrics */}
      <section aria-label={t("summaryAria")} className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Card>
          <CardContent className="p-4">
            <p className="text-[12px] font-medium uppercase tracking-[0.04em] text-text-muted">
              {t("totalTrackedLabel")}
            </p>
            <p className="mt-1 font-mono text-[24px] font-semibold text-text tabular-nums">
              {allCards.length}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-[12px] font-medium uppercase tracking-[0.04em] text-text-muted">
              {t("appliedCountLabel")}
            </p>
            <p className="mt-1 font-mono text-[24px] font-semibold text-text tabular-nums">
              {appliedCount}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-[12px] font-medium uppercase tracking-[0.04em] text-text-muted">
              {t("interviewCountLabel")}
            </p>
            <p className="mt-1 font-mono text-[24px] font-semibold text-accent tabular-nums">
              {interviewCount}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-[12px] font-medium uppercase tracking-[0.04em] text-text-muted">
              {t("noReplyCountLabel")}
            </p>
            <p className="mt-1 font-mono text-[24px] font-semibold text-warning-text tabular-nums">
              {noReplyCount}
            </p>
          </CardContent>
        </Card>
      </section>

      {errorMsg ? (
        <Card className="border-danger/30 bg-danger-soft">
          <CardContent className="flex flex-wrap items-center justify-between gap-3 p-5">
            <div className="flex items-start gap-2.5 text-danger-text">
              <AlertCircle className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
              <div>
                <p className="text-[16px] font-semibold">{t("loadingErrorTitle")}</p>
                <p className="text-[14px]">{errorMsg}</p>
              </div>
            </div>
            <Button type="button" variant="outline" size="sm" onClick={() => void reloadAll()} className="min-h-[44px]">
              {t("retryButton")}
            </Button>
          </CardContent>
        </Card>
      ) : null}

      {/* Kanban Board */}
      {!errorMsg && allCards.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-start gap-3 p-6">
            <h2 className="text-[18px] font-semibold text-text">{t("emptyBoardTitle")}</h2>
            <p className="max-w-2xl text-[14px] text-text-muted">{t("emptyBoardBody")}</p>
            <Button asChild size="sm" className="min-h-[44px]">
              <Link href="/dashboard">{t("browseMatchesCta")}</Link>
            </Button>
          </CardContent>
        </Card>
      ) : (
        <section aria-label={t("boardTab")}>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
            {columns.map((column) => (
              <div
                key={column.stage}
                data-testid={`tracker-column-${column.stage}`}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDropStage(column.stage);
                }}
                onDragLeave={() => {
                  if (dropStage === column.stage) setDropStage(null);
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  setDropStage(null);
                  const droppedId = e.dataTransfer.getData("text/plain") || draggedJobId;
                  setDraggedJobId(null);
                  if (droppedId) {
                    void handleMoveStage(droppedId, column.stage);
                  }
                }}
                className={cn(
                  "flex min-w-0 flex-col rounded-[12px] border border-border bg-surface-muted/60 p-3 transition-shadow",
                  dropStage === column.stage ? "ring-2 ring-accent" : "",
                )}
              >
                <div className="mb-3 flex items-center justify-between gap-2 border-b border-border pb-2">
                  <h2 className="text-[16px] font-semibold text-text">{column.label}</h2>
                  <Badge variant="neutral" className="font-mono tabular-nums">
                    {column.count}
                  </Badge>
                </div>

                {column.cards.length === 0 ? (
                  <p className="rounded-[8px] border border-dashed border-border bg-surface/50 px-3 py-6 text-center text-[12px] text-text-muted">
                    {t("emptyColumnLabel")}
                  </p>
                ) : (
                  <div className="space-y-3">
                    {column.cards.map((card) => {
                      const safeApply = getSafeExternalUrl(card.apply_url);
                      const appliedStr = formatLocalizedDate(card.applied_at, locale);
                      const isBusy = busyJobId === card.job_id;
                      const reminderVal =
                        card.reminder_interval_days != null
                          ? String(card.reminder_interval_days)
                          : "off";

                      return (
                        <article
                          key={card.job_id}
                          data-testid={`tracker-card-${card.job_id}`}
                          draggable={!isBusy}
                          onDragStart={(e) => {
                            setDraggedJobId(card.job_id);
                            e.dataTransfer.setData("text/plain", card.job_id);
                            e.dataTransfer.effectAllowed = "move";
                          }}
                          onDragEnd={() => {
                            setDraggedJobId(null);
                            setDropStage(null);
                          }}
                          className="min-w-0 space-y-2.5 rounded-[10px] border border-border bg-surface p-3 shadow-xs transition-colors"
                        >
                          <div className="space-y-1">
                            <Link
                              href={`/jobs/${card.job_id}`}
                              lang="en"
                              className="block truncate text-[14px] font-semibold text-text hover:text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                              title={card.title}
                            >
                              {card.title}
                            </Link>
                            <p lang="en" className="truncate text-[12px] font-medium text-text-muted">
                              {card.company}
                            </p>
                            <p className="truncate text-[12px] text-text-muted">
                              {card.location || (card.is_remote ? t("remoteBadge") : tMatches("indiaDefault"))}
                            </p>
                          </div>

                          <div className="flex flex-wrap items-center gap-1.5">
                            <Badge variant="neutral">{card.source_label}</Badge>
                            {card.no_reply_badge ? (
                              <Badge variant="warning">
                                <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>{t("noReplyBadge")}</span>
                              </Badge>
                            ) : null}
                            {!card.is_active ? (
                              <Badge variant="danger">{t("closedBadge")}</Badge>
                            ) : null}
                          </div>

                          {appliedStr ? (
                            <p className="text-[12px] text-text-muted">
                              {t("appliedPrefix")} {appliedStr}
                              {card.days_since_applied != null
                                ? ` · ${card.days_since_applied}d`
                                : ""}
                            </p>
                          ) : null}

                          <div className="space-y-2 border-t border-border pt-2">
                            <div>
                              <label
                                htmlFor={`move-stage-${card.job_id}`}
                                className="block text-[12px] font-medium text-text-muted"
                              >
                                {t("moveStageLabel")}
                              </label>
                              <select
                                id={`move-stage-${card.job_id}`}
                                aria-label={t("moveStageAria", { title: card.title })}
                                value={card.stage}
                                disabled={isBusy}
                                onChange={(e) =>
                                  void handleMoveStage(
                                    card.job_id,
                                    e.target.value as ApplicationStage,
                                  )
                                }
                                className="mt-1 h-11 w-full rounded-[8px] border border-border bg-surface px-2.5 text-[14px] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                              >
                                {TRACKER_STAGE_ORDER.map((stageOpt) => (
                                  <option key={stageOpt} value={stageOpt}>
                                    {t(STAGE_KEY[stageOpt])}
                                  </option>
                                ))}
                              </select>
                            </div>

                            {card.stage === "applied" ? (
                              <div>
                                <label
                                  htmlFor={`reminder-${card.job_id}`}
                                  className="block text-[12px] font-medium text-text-muted"
                                >
                                  {t("reminderLabel")}
                                </label>
                                <select
                                  id={`reminder-${card.job_id}`}
                                  aria-label={t("reminderAria", { title: card.title })}
                                  value={reminderVal}
                                  disabled={isBusy}
                                  onChange={(e) =>
                                    void handleReminderChange(card.job_id, e.target.value)
                                  }
                                  className="mt-1 h-11 w-full rounded-[8px] border border-border bg-surface px-2.5 text-[14px] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                                >
                                  {reminderOptions.map((opt) => (
                                    <option key={opt.value} value={opt.value}>
                                      {opt.label}
                                    </option>
                                  ))}
                                </select>
                              </div>
                            ) : null}
                          </div>

                          <div className="flex flex-wrap items-center gap-2 pt-1">
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              onClick={() => setPrepCard(card)}
                              className="min-h-[44px] flex-1 whitespace-nowrap px-2.5 text-[12px]"
                            >
                              <BookOpenCheck className="h-4 w-4" aria-hidden="true" />
                              <span>{t("interviewPrepButton")}</span>
                            </Button>

                            {safeApply ? (
                              <Button asChild variant="ghost" size="sm" className="min-h-[44px]">
                                <a
                                  href={safeApply}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  aria-label={t("applyExternallyAria", { title: card.title })}
                                >
                                  <ExternalLink className="h-4 w-4" aria-hidden="true" />
                                </a>
                              </Button>
                            ) : null}
                          </div>

                          {card.history && card.history.length > 0 ? (
                            <details className="pt-1 text-[12px] text-text-muted">
                              <summary className="cursor-pointer font-medium hover:text-text">
                                {t("stageHistorySummary")} ({card.history.length})
                              </summary>
                              <ul className="mt-1.5 space-y-1 border-l border-border pl-2.5">
                                {card.history.slice(0, 5).map((ev) => (
                                  <li key={ev.id}>
                                    {ev.from_stage
                                      ? `${t(STAGE_KEY[ev.from_stage])} → ${t(STAGE_KEY[ev.to_stage])}`
                                      : t(STAGE_KEY[ev.to_stage])}{" "}
                                    <span className="font-mono">
                                      ({formatLocalizedDate(ev.at, locale) ?? ""})
                                    </span>
                                  </li>
                                ))}
                              </ul>
                            </details>
                          ) : null}
                        </article>
                      );
                    })}
                  </div>
                )}
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Per-Source Analytics */}
      {analytics ? (
        <section aria-label={t("analyticsTitle")}>
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="space-y-1">
                  <CardTitle as="h2" className="flex items-center gap-2 text-[20px]">
                    <BarChart3 className="h-5 w-5 text-accent" strokeWidth={1.75} aria-hidden="true" />
                    <span>{t("analyticsTitle")}</span>
                  </CardTitle>
                  <CardDescription>{t("analyticsSubtitle")}</CardDescription>
                </div>

                <div className="flex flex-wrap gap-3 text-[12px]">
                  <span className="rounded-[8px] border border-border bg-surface-muted px-3 py-1.5 font-mono text-text tabular-nums">
                    {t("analyticsTotalApplied")}: {analytics.total_applied}
                  </span>
                  <span className="rounded-[8px] border border-border bg-surface-muted px-3 py-1.5 font-mono text-text tabular-nums">
                    {t("analyticsTotalResponses")}: {analytics.total_responses}
                  </span>
                  <span className="rounded-[8px] border border-accent/30 bg-accent-soft px-3 py-1.5 font-mono font-semibold text-accent tabular-nums">
                    {t("analyticsOverallRate")}: {analytics.overall_response_rate_pct}%
                  </span>
                </div>
              </div>
            </CardHeader>

            <CardContent className="space-y-6 pt-5">
              {analytics.sources.length > 0 ? (
                <div className="space-y-3" role="img" aria-label={t("analyticsChartLabel")}>
                  {analytics.sources.map((row) => {
                    const widthPct = Math.max(0, Math.min(100, row.response_rate_pct));
                    return (
                      <div key={row.source_key} className="space-y-1">
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[14px]">
                          <span className="font-medium text-text">{row.source_label}</span>
                          <span className="font-mono text-[12px] text-text-muted tabular-nums">
                            {row.responses_count}/{row.applied_count} ({row.response_rate_pct}%)
                          </span>
                        </div>
                        <div className="h-3 w-full overflow-hidden rounded-full bg-surface-muted">
                          <div
                            className="h-full rounded-full bg-accent transition-all"
                            style={{ width: `${widthPct}%` }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : null}

              <div
                tabIndex={0}
                role="region"
                aria-label={t("analyticsTitle")}
                className="overflow-x-auto rounded-[8px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <table className="w-full min-w-[520px] border-collapse text-left text-[14px]">
                  <thead>
                    <tr className="border-b border-border text-[12px] uppercase tracking-[0.04em] text-text-muted">
                      <th className="py-2 pr-4 font-medium">{t("headerSource")}</th>
                      <th className="py-2 px-3 font-medium">{t("headerApplied")}</th>
                      <th className="py-2 px-3 font-medium">{t("headerResponses")}</th>
                      <th className="py-2 px-3 font-medium">{t("headerRate")}</th>
                      <th className="py-2 pl-3 font-medium">{t("headerSample")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {analytics.sources.map((row) => (
                      <tr key={row.source_key}>
                        <td className="py-2.5 pr-4 font-medium text-text">{row.source_label}</td>
                        <td className="py-2.5 px-3 font-mono tabular-nums">{row.applied_count}</td>
                        <td className="py-2.5 px-3 font-mono tabular-nums">{row.responses_count}</td>
                        <td className="py-2.5 px-3 font-mono font-semibold text-accent tabular-nums">
                          {row.response_rate_pct}%
                        </td>
                        <td className="py-2.5 pl-3">
                          {row.small_sample ? (
                            <Badge variant="warning">{t("smallSampleBadge")}</Badge>
                          ) : (
                            <Badge variant="success">{t("sufficientSampleBadge")}</Badge>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <p className="text-[12px] text-text-muted">{analytics.small_sample_note}</p>
            </CardContent>
          </Card>
        </section>
      ) : null}

      {/* Interview Prep Modal */}
      {prepCard ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="tracker-prep-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4"
        >
          <div className="max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-[14px] border border-border bg-surface p-5 text-text shadow-2xl">
            <div className="mb-4 flex items-start justify-between gap-3 border-b border-border pb-3">
              <div className="min-w-0">
                <h2
                  id="tracker-prep-modal-title"
                  className="text-[18px] font-semibold text-text sm:text-[20px]"
                >
                  {t("prepModalTitle")}
                </h2>
                <p lang="en" className="truncate text-[14px] text-text-muted">
                  {prepCard.title} · {prepCard.company}
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                aria-label={t("closeModal")}
                onClick={() => setPrepCard(null)}
                className="min-h-[44px] shrink-0"
              >
                <X className="h-4 w-4" aria-hidden="true" />
                <span>{t("closeModal")}</span>
              </Button>
            </div>

            <InterviewPrepPanel jobId={prepCard.job_id} autoLoad compact />
          </div>
        </div>
      ) : null}
    </div>
  );
}
