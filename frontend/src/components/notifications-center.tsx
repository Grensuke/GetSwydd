"use client";

import {
  AlertCircle,
  ArrowRight,
  Bookmark,
  Check,
  CheckCheck,
  Clock,
  ExternalLink,
  Mail,
  Search,
  SlidersHorizontal,
  Sparkles,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { dispatchUnreadCountUpdate } from "@/components/app-shell";
import { EmptyState } from "@/components/empty-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  apiClient,
  extractApiError,
  type NotificationListResponse,
  type NotificationPublic,
} from "@/lib/api-client";
import { getSafeExternalUrl } from "@/lib/job-format";
import {
  formatNotificationClock,
  groupNotificationsByDay,
  readDigestList,
  readNumberField,
  readReasonsList,
  readStringField,
} from "@/lib/notification-format";
import { SEARCH_STRINGS } from "@/lib/i18n/search-strings";
import { cn } from "@/lib/utils";

function formatLocationLabel(payload: Record<string, unknown>): string {
  const loc = readStringField(payload, "location").trim();
  const isRemote = payload.is_remote === true;
  if (loc && isRemote) return `${loc} · Remote ok`;
  if (loc) return loc;
  if (isRemote) return "Remote (India eligible)";
  return "India";
}

function NotificationTypeBadge({ item }: { item: NotificationPublic }) {
  const payload = item.payload_json ?? {};
  if (item.kind === "new_strong_match") {
    const score = readNumberField(payload, "final_score");
    const priority = readStringField(payload, "priority");
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="accent">Strong match</Badge>
        {score !== null ? (
          <Badge variant="neutral" className="font-mono tabular-nums">
            {Math.round(score)}% fit
          </Badge>
        ) : null}
        {priority === "apply_soon" ? <Badge variant="warning">Apply soon</Badge> : null}
      </div>
    );
  }
  if (item.kind === "saved_search_match") {
    const searchName = readStringField(payload, "search_name");
    const score = readNumberField(payload, "final_score");
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="accent">{SEARCH_STRINGS.savedSearchNotificationBadge}</Badge>
        {searchName ? <Badge variant="neutral">{searchName}</Badge> : null}
        {score !== null ? (
          <Badge variant="neutral" className="font-mono tabular-nums">
            {Math.round(score)}% fit
          </Badge>
        ) : null}
      </div>
    );
  }
  if (item.kind === "deadline_reminder") {
    const daysLeft = readNumberField(payload, "days_left");
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="warning">Deadline reminder</Badge>
        {daysLeft !== null ? (
          <Badge variant="neutral" className="font-mono tabular-nums">
            Due in {daysLeft} {daysLeft === 1 ? "day" : "days"}
          </Badge>
        ) : null}
      </div>
    );
  }
  if (item.kind === "daily_digest") {
    const matchesCnt = readNumberField(payload, "new_matches_count") ?? 0;
    const dlCnt = readNumberField(payload, "upcoming_deadlines_count") ?? 0;
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="neutral">Daily digest</Badge>
        <span className="font-mono text-[12px] text-text-muted tabular-nums">
          {matchesCnt} {matchesCnt === 1 ? "match" : "matches"} · {dlCnt}{" "}
          {dlCnt === 1 ? "deadline" : "deadlines"}
        </span>
      </div>
    );
  }
  if (item.kind === "application_followup") {
    const daysSinceApplied = readNumberField(payload, "days_since_applied");
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="warning">Follow-up reminder</Badge>
        {daysSinceApplied !== null ? (
          <Badge variant="neutral" className="font-mono tabular-nums">
            {daysSinceApplied} {daysSinceApplied === 1 ? "day" : "days"} in Applied
          </Badge>
        ) : null}
      </div>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Badge variant="neutral">Saved reminder</Badge>
    </div>
  );
}

function NotificationKindIcon({ kind }: { kind: NotificationPublic["kind"] }) {
  if (kind === "new_strong_match") {
    return (
      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-[10px] bg-accent-soft text-accent">
        <Sparkles className="h-[18px] w-[18px]" strokeWidth={1.75} aria-hidden="true" />
      </div>
    );
  }
  if (kind === "saved_search_match") {
    return (
      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-[10px] bg-accent-soft text-accent">
        <Search className="h-[18px] w-[18px]" strokeWidth={1.75} aria-hidden="true" />
      </div>
    );
  }
  if (kind === "deadline_reminder" || kind === "application_followup") {
    return (
      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-[10px] bg-warning-soft text-warning-text">
        <Clock className="h-[18px] w-[18px]" strokeWidth={1.75} aria-hidden="true" />
      </div>
    );
  }
  if (kind === "saved_nudge") {
    return (
      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-[10px] bg-surface-muted text-text-muted">
        <Bookmark className="h-[18px] w-[18px]" strokeWidth={1.75} aria-hidden="true" />
      </div>
    );
  }
  return (
    <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-[10px] bg-surface-muted text-text">
      <Mail className="h-[18px] w-[18px]" strokeWidth={1.75} aria-hidden="true" />
    </div>
  );
}

export function NotificationsCenter({
  initialData,
  initialErrorStatus,
  timezone = "Asia/Kolkata",
  emailVerified = true,
}: {
  initialData: NotificationListResponse | null;
  initialErrorStatus: number | null;
  timezone?: string;
  emailVerified?: boolean;
}) {
  const [items, setItems] = useState<NotificationPublic[]>(initialData?.items ?? []);
  const [unreadCount, setUnreadCount] = useState<number>(initialData?.unread_count ?? 0);
  const [hasMore, setHasMore] = useState<boolean>(initialData?.has_more ?? false);
  const [errorMsg, setErrorMsg] = useState<string | null>(
    initialErrorStatus ? "Unable to load notifications right now. Please try again." : null,
  );
  const [activeTab, setActiveTab] = useState<"all" | "unread">("all");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [markingAll, setMarkingAll] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);

  useEffect(() => {
    if (typeof initialData?.unread_count === "number") {
      dispatchUnreadCountUpdate(initialData.unread_count);
    }
  }, [initialData?.unread_count]);

  const visibleItems = useMemo(
    () => (activeTab === "unread" ? items.filter((item) => item.read_at === null) : items),
    [activeTab, items],
  );

  const dayGroups = useMemo(
    () => groupNotificationsByDay(visibleItems, timezone),
    [visibleItems, timezone],
  );

  async function reloadList() {
    setErrorMsg(null);
    const { data, error, response } = await apiClient.GET("/api/v1/notifications", {
      params: { query: { limit: 30, offset: 0 } },
    });
    if (error || !response.ok || !data) {
      setErrorMsg(extractApiError(error, response.status).message);
      return;
    }
    setItems(data.items);
    setUnreadCount(data.unread_count);
    setHasMore(data.has_more);
    dispatchUnreadCountUpdate(data.unread_count);
  }

  async function handleLoadMore() {
    setLoadingMore(true);
    const { data, error, response } = await apiClient.GET("/api/v1/notifications", {
      params: { query: { limit: 30, offset: items.length } },
    });
    setLoadingMore(false);
    if (error || !response.ok || !data) {
      toast.error(extractApiError(error, response.status).message);
      return;
    }
    setItems((prev) => {
      const seen = new Set(prev.map((x) => x.id));
      return [...prev, ...data.items.filter((x) => !seen.has(x.id))];
    });
    setUnreadCount(data.unread_count);
    setHasMore(data.has_more);
    dispatchUnreadCountUpdate(data.unread_count);
  }

  async function handleMarkRead(notificationId: string) {
    const prevItems = items;
    const prevUnread = unreadCount;
    const nowIso = new Date().toISOString();

    setBusyId(notificationId);
    setItems((curr) =>
      curr.map((item) =>
        item.id === notificationId && !item.read_at ? { ...item, read_at: nowIso } : item,
      ),
    );
    const optimisticUnread = Math.max(0, prevUnread - 1);
    setUnreadCount(optimisticUnread);
    dispatchUnreadCountUpdate(optimisticUnread);

    const { data, error, response } = await apiClient.POST(
      "/api/v1/notifications/{notification_id}/read",
      { params: { path: { notification_id: notificationId } } },
    );
    setBusyId(null);

    if (error || !response.ok || !data) {
      setItems(prevItems);
      setUnreadCount(prevUnread);
      dispatchUnreadCountUpdate(prevUnread);
      toast.error(extractApiError(error, response.status).message);
      return;
    }

    setItems((curr) =>
      curr.map((item) => (item.id === notificationId ? data.notification : item)),
    );
    setUnreadCount(data.unread_count);
    dispatchUnreadCountUpdate(data.unread_count);
  }

  async function handleMarkAllRead() {
    if (unreadCount === 0) return;
    const prevItems = items;
    const prevUnread = unreadCount;
    const nowIso = new Date().toISOString();

    setMarkingAll(true);
    setItems((curr) => curr.map((item) => (item.read_at ? item : { ...item, read_at: nowIso })));
    setUnreadCount(0);
    dispatchUnreadCountUpdate(0);

    const { data, error, response } = await apiClient.POST("/api/v1/notifications/read-all");
    setMarkingAll(false);

    if (error || !response.ok || !data) {
      setItems(prevItems);
      setUnreadCount(prevUnread);
      dispatchUnreadCountUpdate(prevUnread);
      toast.error(extractApiError(error, response.status).message);
      return;
    }
    setUnreadCount(data.unread_count);
    dispatchUnreadCountUpdate(data.unread_count);
    toast.success("All notifications marked as read.");
  }

  function renderNotificationList() {
    if (errorMsg) {
      return (
        <Card role="alert" className="border-danger/40 bg-danger-soft/50">
          <CardContent className="flex flex-col gap-3 p-6 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-3">
              <AlertCircle
                className="mt-0.5 h-5 w-5 shrink-0 text-danger-text"
                strokeWidth={1.75}
                aria-hidden="true"
              />
              <div>
                <p className="text-[14px] font-semibold text-text">Could not load alerts</p>
                <p className="mt-0.5 text-[14px] text-text-muted">{errorMsg}</p>
              </div>
            </div>
            <Button
              type="button"
              variant="outline"
              onClick={() => void reloadList()}
              className="min-h-[44px] shrink-0"
            >
              Try again
            </Button>
          </CardContent>
        </Card>
      );
    }

    if (visibleItems.length === 0) {
      return (
        <EmptyState
          title={activeTab === "unread" ? "All caught up" : "No notifications yet"}
          description={
            activeTab === "unread"
              ? "You have read every alert in your inbox. Switch to All to review past updates."
              : emailVerified
                ? "Strong job matches, confirmed application deadlines, and daily digests appear here after each pipeline run."
                : "In-app alerts appear here after matching runs. Verify your email to enable daily digest and deadline emails."
          }
          action={
            <div className="flex flex-wrap justify-center gap-3">
              {activeTab === "unread" ? (
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setActiveTab("all")}
                  className="min-h-[44px]"
                >
                  View all alerts
                </Button>
              ) : (
                <Button asChild variant="outline" className="min-h-[44px]">
                  <Link href="/dashboard">Browse matches</Link>
                </Button>
              )}
              <Button asChild className="min-h-[44px]">
                <Link href="/settings">Notification settings</Link>
              </Button>
            </div>
          }
        />
      );
    }

    return (
      <div className="space-y-8">
        {dayGroups.map((group) => (
          <section key={group.key} aria-label={group.label} className="space-y-3">
            <div className="flex items-center justify-between border-b border-border pb-2">
              <h2 className="text-[14px] font-semibold uppercase tracking-[0.04em] text-text-muted">
                {group.label}
              </h2>
              <span className="font-mono text-[12px] text-text-muted tabular-nums">
                {group.items.length} {group.items.length === 1 ? "alert" : "alerts"}
              </span>
            </div>

            <div className="space-y-3">
              {group.items.map((item) => {
                const payload = item.payload_json ?? {};
                const isUnread = item.read_at === null;
                const safeApplyUrl = getSafeExternalUrl(readStringField(payload, "apply_url"));
                const title = readStringField(payload, "title");
                const company = readStringField(payload, "company");
                const deadline = readStringField(payload, "deadline");
                const reasons = readReasonsList(payload);
                const digestMatches = readDigestList(payload, "matches");
                const digestDeadlines = readDigestList(payload, "deadlines");
                const clockStr = formatNotificationClock(item.sent_at ?? item.created_at, timezone);

                return (
                  <Card
                    key={item.id}
                    className={cn(
                      "transition-colors",
                      isUnread
                        ? "border-accent/40 bg-surface shadow-xs"
                        : "border-border bg-surface/75",
                    )}
                  >
                    <CardContent className="p-4 sm:p-5">
                      <div className="flex items-start gap-3 sm:gap-4">
                        <NotificationKindIcon kind={item.kind} />

                        <div className="min-w-0 flex-1 space-y-2.5">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <NotificationTypeBadge item={item} />
                            <div className="flex items-center gap-2">
                              {isUnread ? (
                                <Badge variant="accent">Unread</Badge>
                              ) : (
                                <span className="text-[12px] text-text-muted">Read</span>
                              )}
                              {clockStr ? (
                                <span className="font-mono text-[12px] text-text-muted tabular-nums">
                                  {clockStr}
                                </span>
                              ) : null}
                            </div>
                          </div>

                          {item.kind === "daily_digest" ? (
                            <div className="space-y-3">
                              <p className="text-[16px] font-semibold text-text">
                                Daily opportunity summary
                              </p>
                              {digestMatches.length > 0 ? (
                                <div className="space-y-1.5">
                                  <p className="text-[12px] font-medium uppercase tracking-[0.04em] text-text-muted">
                                    New strong matches
                                  </p>
                                  <ul className="space-y-1.5">
                                    {digestMatches.map((entry, idx) => (
                                      <li
                                        key={entry.jobId ?? `m-${idx}`}
                                        className="flex flex-wrap items-center justify-between gap-2 rounded-[8px] bg-surface-muted px-3 py-2 text-[14px]"
                                      >
                                        <span className="min-w-0 truncate font-medium text-text">
                                          {entry.title} ·{" "}
                                          <span className="font-normal text-text-muted">
                                            {entry.company}
                                          </span>
                                        </span>
                                        <div className="flex shrink-0 items-center gap-2">
                                          {entry.finalScore !== null ? (
                                            <span className="font-mono text-[12px] text-text-muted tabular-nums">
                                              {Math.round(entry.finalScore)}%
                                            </span>
                                          ) : null}
                                          {entry.jobId ? (
                                            <Link
                                              href={`/jobs/${entry.jobId}`}
                                              className="inline-flex items-center gap-1 text-[12px] font-medium text-accent hover:underline"
                                            >
                                              View
                                              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                                            </Link>
                                          ) : null}
                                        </div>
                                      </li>
                                    ))}
                                  </ul>
                                </div>
                              ) : null}
                              {digestDeadlines.length > 0 ? (
                                <div className="space-y-1.5">
                                  <p className="text-[12px] font-medium uppercase tracking-[0.04em] text-text-muted">
                                    Upcoming deadlines
                                  </p>
                                  <ul className="space-y-1.5">
                                    {digestDeadlines.map((entry, idx) => (
                                      <li
                                        key={entry.jobId ?? `d-${idx}`}
                                        className="flex flex-wrap items-center justify-between gap-2 rounded-[8px] bg-surface-muted px-3 py-2 text-[14px]"
                                      >
                                        <span className="min-w-0 truncate font-medium text-text">
                                          {entry.title} ·{" "}
                                          <span className="font-normal text-text-muted">
                                            {entry.company}
                                          </span>
                                        </span>
                                        {entry.deadline ? (
                                          <span className="font-mono text-[12px] text-warning-text tabular-nums">
                                            Due {entry.deadline}
                                          </span>
                                        ) : null}
                                      </li>
                                    ))}
                                  </ul>
                                </div>
                              ) : null}
                            </div>
                          ) : (
                            <div className="space-y-1.5">
                              <h3 className="text-[16px] font-semibold leading-snug text-text">
                                {title || "Opportunity update"}
                              </h3>
                              <p className="text-[14px] text-text-muted">
                                {company ? `${company} · ` : ""}
                                {formatLocationLabel(payload)}
                                {deadline ? ` · Deadline ${deadline}` : ""}
                              </p>
                              {reasons.length > 0 ? (
                                <ul className="space-y-1 pt-1 text-[14px] leading-relaxed text-text-muted">
                                  {reasons.slice(0, 2).map((reason, idx) => (
                                    <li key={idx}>• {reason}</li>
                                  ))}
                                </ul>
                              ) : null}
                              {item.kind === "saved_nudge" ? (
                                <p className="text-[14px] text-text-muted">
                                  You saved this opportunity over a week ago. Review details or mark
                                  applied once submitted.
                                </p>
                              ) : null}
                              {item.kind === "application_followup" ? (
                                <p className="text-[14px] text-text-muted">
                                  This card is still in Applied. Check your inbox or update its stage on
                                  the Tracker board if you received a response.
                                </p>
                              ) : null}
                            </div>
                          )}

                          <div className="flex flex-wrap items-center gap-2 pt-1">
                            {item.job_id ? (
                              <Button asChild size="sm" variant="outline" className="min-h-[44px]">
                                <Link href={`/jobs/${item.job_id}`}>
                                  View opportunity
                                  <ArrowRight className="ml-1.5 h-4 w-4" aria-hidden="true" />
                                </Link>
                              </Button>
                            ) : item.kind === "daily_digest" ? (
                              <Button asChild size="sm" variant="outline" className="min-h-[44px]">
                                <Link href="/dashboard">
                                  Open dashboard
                                  <ArrowRight className="ml-1.5 h-4 w-4" aria-hidden="true" />
                                </Link>
                              </Button>
                            ) : (
                              <span className="inline-flex min-h-[44px] items-center text-[12px] text-text-muted">
                                Listing closed or removed
                              </span>
                            )}

                            {safeApplyUrl ? (
                              <Button asChild size="sm" variant="ghost" className="min-h-[44px]">
                                <a href={safeApplyUrl} target="_blank" rel="noopener noreferrer">
                                  Apply directly
                                  <ExternalLink className="ml-1.5 h-4 w-4" aria-hidden="true" />
                                </a>
                              </Button>
                            ) : null}

                            {isUnread ? (
                              <Button
                                type="button"
                                size="sm"
                                variant="ghost"
                                disabled={busyId === item.id}
                                onClick={() => void handleMarkRead(item.id)}
                                className="min-h-[44px]"
                              >
                                <Check className="mr-1.5 h-4 w-4" aria-hidden="true" />
                                {busyId === item.id ? "Marking..." : "Mark read"}
                              </Button>
                            ) : null}
                          </div>
                        </div>
                      </div>
                    </CardContent>
                  </Card>
                );
              })}
            </div>
          </section>
        ))}

        {hasMore ? (
          <div className="flex justify-center pt-2">
            <Button
              type="button"
              variant="outline"
              onClick={() => void handleLoadMore()}
              disabled={loadingMore}
              className="min-h-[44px]"
            >
              {loadingMore ? "Loading..." : "Load earlier alerts"}
            </Button>
          </div>
        ) : null}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h1 className="text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px]">
            Notifications
          </h1>
          <p className="mt-1 text-[16px] text-text-muted">
            Strong match alerts, confirmed deadline reminders, and daily opportunity digests.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={() => void handleMarkAllRead()}
            disabled={unreadCount === 0 || markingAll}
            className="min-h-[44px]"
          >
            <CheckCheck className="mr-2 h-4 w-4" aria-hidden="true" />
            {markingAll ? "Marking all..." : "Mark all read"}
          </Button>
          <Button asChild variant="outline" className="min-h-[44px]">
            <Link href="/settings">
              <SlidersHorizontal className="mr-2 h-4 w-4" aria-hidden="true" />
              Preferences
            </Link>
          </Button>
        </div>
      </div>

      <Tabs
        value={activeTab}
        onValueChange={(val) => setActiveTab(val === "unread" ? "unread" : "all")}
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <TabsList>
            <TabsTrigger value="all" className="min-h-[40px] px-4">
              All ({items.length})
            </TabsTrigger>
            <TabsTrigger value="unread" className="min-h-[40px] px-4">
              Unread ({unreadCount})
            </TabsTrigger>
          </TabsList>
          <span className="font-mono text-[12px] text-text-muted tabular-nums">
            Timezone: {timezone}
          </span>
        </div>

        <TabsContent value="all" className="mt-4">
          {renderNotificationList()}
        </TabsContent>
        <TabsContent value="unread" className="mt-4">
          {renderNotificationList()}
        </TabsContent>
      </Tabs>
    </div>
  );
}
