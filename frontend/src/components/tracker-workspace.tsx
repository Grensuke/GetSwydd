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
import { TRACKER_STAGE_ORDER, TRACKER_STRINGS } from "@/lib/i18n/tracker-strings";
import { getSafeExternalUrl } from "@/lib/job-format";
import { cn } from "@/lib/utils";

function formatShortDate(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return new Intl.DateTimeFormat("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
  }).format(d);
}

function buildColumns(board: TrackerBoardResponse | null) {
  const counts = new Map<ApplicationStage, number>();
  for (const col of board?.columns ?? []) {
    counts.set(col.stage, col.count);
  }
  const cards = board?.cards ?? [];
  return TRACKER_STAGE_ORDER.map((stage) => {
    const columnCards = cards.filter((c) => c.stage === stage);
    return {
      stage,
      label: TRACKER_STRINGS.stageLabels[stage],
      count: counts.get(stage) ?? columnCards.length,
      cards: columnCards,
    };
  });
}

function recomputeBoardColumns(cards: TrackerCardPublic[], threshold: number): TrackerBoardResponse {
  return {
    no_reply_threshold_days: threshold,
    cards,
    columns: TRACKER_STAGE_ORDER.map((stage) => ({
      stage,
      label: TRACKER_STRINGS.stageLabels[stage],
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
      setErrorMsg(extractApiError(boardRes.error, boardRes.response.status).message);
      return;
    }
    setBoard(boardRes.data);
    if (analyticsRes.data && analyticsRes.response.ok) {
      setAnalytics(analyticsRes.data);
    }
  }, []);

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
    setBoard(recomputeBoardColumns(optimisticCards, board.no_reply_threshold_days));

    const { data, error, response } = await apiClient.PATCH("/api/v1/tracker/{job_id}", {
      params: { path: { job_id: jobId } },
      body: { stage: nextStage, update_reminder: false },
    });
    setBusyJobId(null);

    if (error || !response.ok || !data) {
      setBoard(prevBoard);
      toast.error(extractApiError(error, response.status).message);
      return;
    }

    setBoard((curr) =>
      curr
        ? recomputeBoardColumns(
            curr.cards.map((c) => (c.job_id === jobId ? data : c)),
            curr.no_reply_threshold_days,
          )
        : curr,
    );
    const analyticsRes = await apiClient.GET("/api/v1/tracker/analytics");
    if (analyticsRes.data && analyticsRes.response.ok) {
      setAnalytics(analyticsRes.data);
    }
    toast.success(`${TRACKER_STRINGS.moveSuccessPrefix} ${TRACKER_STRINGS.stageLabels[nextStage]}.`);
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
      toast.error(extractApiError(error, response.status).message);
      return;
    }

    setBoard((curr) =>
      curr
        ? recomputeBoardColumns(
            curr.cards.map((c) => (c.job_id === jobId ? data : c)),
            curr.no_reply_threshold_days,
          )
        : curr,
    );
    toast.success(TRACKER_STRINGS.reminderUpdatedMessage);
  }

  const columns = buildColumns(board);
  const allCards = board?.cards ?? [];
  const noReplyCount = allCards.filter((c) => c.no_reply_badge).length;
  const appliedCount = allCards.filter((c) => c.stage === "applied").length;
  const interviewCount = allCards.filter((c) => c.stage === "interview").length;

  return (
    <div className="mx-auto w-full max-w-[1360px] space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 space-y-1.5">
          <h1 className="flex items-center gap-2.5 text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px]">
            <Kanban className="h-6 w-6 shrink-0 text-accent" strokeWidth={1.75} aria-hidden="true" />
            <span>{TRACKER_STRINGS.pageTitle}</span>
          </h1>
          <p className="max-w-3xl text-[14px] text-text-muted sm:text-[16px]">
            {TRACKER_STRINGS.pageSubtitle}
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
          <span>{TRACKER_STRINGS.reloadButton}</span>
        </Button>
      </div>

      {/* Summary metrics */}
      <section aria-label="Tracker summary" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Card>
          <CardContent className="p-4">
            <p className="text-[12px] font-medium uppercase tracking-[0.04em] text-text-muted">
              {TRACKER_STRINGS.totalTrackedLabel}
            </p>
            <p className="mt-1 font-mono text-[24px] font-semibold text-text tabular-nums">
              {allCards.length}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-[12px] font-medium uppercase tracking-[0.04em] text-text-muted">
              {TRACKER_STRINGS.appliedCountLabel}
            </p>
            <p className="mt-1 font-mono text-[24px] font-semibold text-text tabular-nums">
              {appliedCount}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-[12px] font-medium uppercase tracking-[0.04em] text-text-muted">
              {TRACKER_STRINGS.interviewCountLabel}
            </p>
            <p className="mt-1 font-mono text-[24px] font-semibold text-accent tabular-nums">
              {interviewCount}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="p-4">
            <p className="text-[12px] font-medium uppercase tracking-[0.04em] text-text-muted">
              {TRACKER_STRINGS.noReplyCountLabel}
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
                <p className="text-[16px] font-semibold">{TRACKER_STRINGS.loadingErrorTitle}</p>
                <p className="text-[14px]">{errorMsg}</p>
              </div>
            </div>
            <Button type="button" variant="outline" size="sm" onClick={() => void reloadAll()}>
              {TRACKER_STRINGS.retryButton}
            </Button>
          </CardContent>
        </Card>
      ) : null}

      {/* Kanban Board */}
      {!errorMsg && allCards.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-start gap-3 p-6">
            <h2 className="text-[18px] font-semibold text-text">{TRACKER_STRINGS.emptyBoardTitle}</h2>
            <p className="max-w-2xl text-[14px] text-text-muted">{TRACKER_STRINGS.emptyBoardBody}</p>
            <Button asChild size="sm" className="min-h-[44px]">
              <Link href="/dashboard">{TRACKER_STRINGS.browseMatchesCta}</Link>
            </Button>
          </CardContent>
        </Card>
      ) : (
        <section aria-label={TRACKER_STRINGS.boardTab}>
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
                    {TRACKER_STRINGS.emptyColumnLabel}
                  </p>
                ) : (
                  <div className="space-y-3">
                    {column.cards.map((card) => {
                      const safeApply = getSafeExternalUrl(card.apply_url);
                      const appliedStr = formatShortDate(card.applied_at);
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
                              className="block truncate text-[14px] font-semibold text-text hover:text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                              title={card.title}
                            >
                              {card.title}
                            </Link>
                            <p className="truncate text-[12px] font-medium text-text-muted">
                              {card.company}
                            </p>
                            <p className="truncate text-[12px] text-text-muted">
                              {card.location || (card.is_remote ? TRACKER_STRINGS.remoteBadge : "India")}
                            </p>
                          </div>

                          <div className="flex flex-wrap items-center gap-1.5">
                            <Badge variant="neutral">{card.source_label}</Badge>
                            {card.no_reply_badge ? (
                              <Badge variant="warning">
                                <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>{TRACKER_STRINGS.noReplyBadge}</span>
                              </Badge>
                            ) : null}
                            {!card.is_active ? (
                              <Badge variant="danger">{TRACKER_STRINGS.closedBadge}</Badge>
                            ) : null}
                          </div>

                          {appliedStr ? (
                            <p className="text-[12px] text-text-muted">
                              {TRACKER_STRINGS.appliedPrefix} {appliedStr}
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
                                {TRACKER_STRINGS.moveStageLabel}
                              </label>
                              <select
                                id={`move-stage-${card.job_id}`}
                                aria-label={`Move stage for ${card.title}`}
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
                                    {TRACKER_STRINGS.stageLabels[stageOpt]}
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
                                  {TRACKER_STRINGS.reminderLabel}
                                </label>
                                <select
                                  id={`reminder-${card.job_id}`}
                                  aria-label={`Follow-up reminder for ${card.title}`}
                                  value={reminderVal}
                                  disabled={isBusy}
                                  onChange={(e) =>
                                    void handleReminderChange(card.job_id, e.target.value)
                                  }
                                  className="mt-1 h-11 w-full rounded-[8px] border border-border bg-surface px-2.5 text-[14px] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                                >
                                  {TRACKER_STRINGS.reminderOptions.map((opt) => (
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
                              <span>{TRACKER_STRINGS.interviewPrepButton}</span>
                            </Button>

                            {safeApply ? (
                              <Button asChild variant="ghost" size="sm" className="min-h-[44px]">
                                <a
                                  href={safeApply}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  aria-label={`${TRACKER_STRINGS.applyExternallyLink} for ${card.title}`}
                                >
                                  <ExternalLink className="h-4 w-4" aria-hidden="true" />
                                </a>
                              </Button>
                            ) : null}
                          </div>

                          {card.history && card.history.length > 0 ? (
                            <details className="pt-1 text-[12px] text-text-muted">
                              <summary className="cursor-pointer font-medium hover:text-text">
                                {TRACKER_STRINGS.stageHistorySummary} ({card.history.length})
                              </summary>
                              <ul className="mt-1.5 space-y-1 border-l border-border pl-2.5">
                                {card.history.slice(0, 5).map((ev) => (
                                  <li key={ev.id}>
                                    {ev.from_stage
                                      ? `${TRACKER_STRINGS.stageLabels[ev.from_stage]} → ${TRACKER_STRINGS.stageLabels[ev.to_stage]}`
                                      : TRACKER_STRINGS.stageLabels[ev.to_stage]}{" "}
                                    <span className="font-mono">
                                      ({formatShortDate(ev.at) ?? ""})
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
        <section aria-label={TRACKER_STRINGS.analyticsTitle}>
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="space-y-1">
                  <CardTitle as="h2" className="flex items-center gap-2 text-[20px]">
                    <BarChart3 className="h-5 w-5 text-accent" strokeWidth={1.75} aria-hidden="true" />
                    <span>{TRACKER_STRINGS.analyticsTitle}</span>
                  </CardTitle>
                  <CardDescription>{TRACKER_STRINGS.analyticsSubtitle}</CardDescription>
                </div>

                <div className="flex flex-wrap gap-3 text-[12px]">
                  <span className="rounded-[8px] border border-border bg-surface-muted px-3 py-1.5 font-mono text-text tabular-nums">
                    {TRACKER_STRINGS.analyticsTotalApplied}: {analytics.total_applied}
                  </span>
                  <span className="rounded-[8px] border border-border bg-surface-muted px-3 py-1.5 font-mono text-text tabular-nums">
                    {TRACKER_STRINGS.analyticsTotalResponses}: {analytics.total_responses}
                  </span>
                  <span className="rounded-[8px] border border-accent/30 bg-accent-soft px-3 py-1.5 font-mono font-semibold text-accent tabular-nums">
                    {TRACKER_STRINGS.analyticsOverallRate}: {analytics.overall_response_rate_pct}%
                  </span>
                </div>
              </div>
            </CardHeader>

            <CardContent className="space-y-6 pt-5">
              {analytics.sources.length > 0 ? (
                <div className="space-y-3" role="img" aria-label={TRACKER_STRINGS.analyticsChartLabel}>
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
                aria-label={TRACKER_STRINGS.analyticsTitle}
                className="overflow-x-auto rounded-[8px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <table className="w-full min-w-[520px] border-collapse text-left text-[14px]">
                  <thead>
                    <tr className="border-b border-border text-[12px] uppercase tracking-[0.04em] text-text-muted">
                      <th className="py-2 pr-4 font-medium">
                        {TRACKER_STRINGS.analyticsTableHeaders.source}
                      </th>
                      <th className="py-2 px-3 font-medium">
                        {TRACKER_STRINGS.analyticsTableHeaders.applied}
                      </th>
                      <th className="py-2 px-3 font-medium">
                        {TRACKER_STRINGS.analyticsTableHeaders.responses}
                      </th>
                      <th className="py-2 px-3 font-medium">
                        {TRACKER_STRINGS.analyticsTableHeaders.rate}
                      </th>
                      <th className="py-2 pl-3 font-medium">
                        {TRACKER_STRINGS.analyticsTableHeaders.sample}
                      </th>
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
                            <Badge variant="warning">{TRACKER_STRINGS.smallSampleBadge}</Badge>
                          ) : (
                            <Badge variant="success">{TRACKER_STRINGS.sufficientSampleBadge}</Badge>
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
                  {TRACKER_STRINGS.prepModalTitle}
                </h2>
                <p className="truncate text-[14px] text-text-muted">
                  {prepCard.title} · {prepCard.company}
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                aria-label={TRACKER_STRINGS.closeModalButton}
                onClick={() => setPrepCard(null)}
                className="min-h-[44px] shrink-0"
              >
                <X className="h-4 w-4" aria-hidden="true" />
                <span>{TRACKER_STRINGS.closeModalButton}</span>
              </Button>
            </div>

            <InterviewPrepPanel jobId={prepCard.job_id} autoLoad compact />
          </div>
        </div>
      ) : null}
    </div>
  );
}
