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
  Volume2,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { dispatchUnreadCountUpdate } from "@/components/app-shell";
import { EmptyState } from "@/components/empty-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { triggerAlertCue } from "@/lib/alert-cues";
import {
  apiClient,
  extractApiError,
  type NotificationListResponse,
  type NotificationPublic,
} from "@/lib/api-client";
import { formatApiError } from "@/lib/i18n/errors";
import { classifyMatchReason } from "@/lib/i18n/match-reasons";
import { getSafeExternalUrl } from "@/lib/job-format";
import {
  formatNotificationClock,
  groupNotificationsByDay,
  readDigestList,
  readNumberField,
  readReasonsList,
  readStringField,
} from "@/lib/notification-format";
import { cn } from "@/lib/utils";

function formatLocationLabel(
  payload: Record<string, unknown>,
  labels: { remoteSuffix: string; remoteIndia: string; indiaDefault: string },
): string {
  const loc = readStringField(payload, "location").trim();
  const isRemote = payload.is_remote === true;
  if (loc && isRemote) return `${loc}${labels.remoteSuffix}`;
  if (loc) return loc;
  if (isRemote) return labels.remoteIndia;
  return labels.indiaDefault;
}

function NotificationTypeBadge({ item }: { item: NotificationPublic }) {
  const t = useTranslations("notifications");
  const tMatches = useTranslations("matches");
  const payload = item.payload_json ?? {};
  if (item.kind === "new_strong_match") {
    const score = readNumberField(payload, "final_score");
    const priority = readStringField(payload, "priority");
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="accent">{t("kindStrongMatch")}</Badge>
        {score !== null ? (
          <Badge variant="neutral" className="font-mono tabular-nums">
            {t("fitPercent", { score: Math.round(score) })}
          </Badge>
        ) : null}
        {priority === "apply_soon" ? (
          <Badge variant="warning">{tMatches("priorityApplySoon")}</Badge>
        ) : null}
      </div>
    );
  }
  if (item.kind === "saved_search_match") {
    const searchName = readStringField(payload, "search_name");
    const score = readNumberField(payload, "final_score");
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="accent">{t("kindSavedSearchMatch")}</Badge>
        {searchName ? <Badge variant="neutral">{searchName}</Badge> : null}
        {score !== null ? (
          <Badge variant="neutral" className="font-mono tabular-nums">
            {t("fitPercent", { score: Math.round(score) })}
          </Badge>
        ) : null}
      </div>
    );
  }
  if (item.kind === "deadline_reminder") {
    const daysLeft = readNumberField(payload, "days_left");
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="warning">{t("kindDeadlineReminder")}</Badge>
        {daysLeft !== null ? (
          <Badge variant="neutral" className="font-mono tabular-nums">
            {t("dueInDays", { days: daysLeft })}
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
        <Badge variant="neutral">{t("kindDailyDigest")}</Badge>
        <span className="font-mono text-[12px] text-text-muted tabular-nums">
          {t("digestCounts", { matches: matchesCnt, deadlines: dlCnt })}
        </span>
      </div>
    );
  }
  if (item.kind === "application_followup") {
    const daysSinceApplied = readNumberField(payload, "days_since_applied");
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="warning">{t("kindFollowupReminder")}</Badge>
        {daysSinceApplied !== null ? (
          <Badge variant="neutral" className="font-mono tabular-nums">
            {t("daysInApplied", { days: daysSinceApplied })}
          </Badge>
        ) : null}
      </div>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Badge variant="neutral">{t("kindSavedReminder")}</Badge>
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
  const t = useTranslations("notifications");
  const tMatches = useTranslations("matches");
  const tCommon = useTranslations("common");
  const tCues = useTranslations("cues");
  const tErr = useTranslations("errors");
  const locale = useLocale();
  const [items, setItems] = useState<NotificationPublic[]>(initialData?.items ?? []);
  const [unreadCount, setUnreadCount] = useState<number>(initialData?.unread_count ?? 0);
  const [hasMore, setHasMore] = useState<boolean>(initialData?.has_more ?? false);
  const [errorMsg, setErrorMsg] = useState<string | null>(
    initialErrorStatus ? t("loadError") : null,
  );
  const [activeTab, setActiveTab] = useState<"all" | "unread">("all");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [markingAll, setMarkingAll] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [voiceFallbackNote, setVoiceFallbackNote] = useState<string | null>(null);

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
      const parsed = extractApiError(error, response.status);
      setErrorMsg(tErr(formatApiError(parsed.code, response.status)));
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
      const parsed = extractApiError(error, response.status);
      toast.error(tErr(formatApiError(parsed.code, response.status)));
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
      const parsed = extractApiError(error, response.status);
      toast.error(tErr(formatApiError(parsed.code, response.status)));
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
      const parsed = extractApiError(error, response.status);
      toast.error(tErr(formatApiError(parsed.code, response.status)));
      return;
    }
    setUnreadCount(data.unread_count);
    dispatchUnreadCountUpdate(data.unread_count);
    toast.success(t("markedAllReadToast"));
  }

  async function handleListenNotification(item: NotificationPublic) {
    setVoiceFallbackNote(null);
    const payload = item.payload_json ?? {};
    const title = readStringField(payload, "title") || t("fallbackTitle");
    const company = readStringField(payload, "company") || tCommon("brandName");
    const deadline = readStringField(payload, "deadline");
    const finalScore = readNumberField(payload, "final_score");
    const spoken =
      item.kind === "deadline_reminder"
        ? tCues("deadlineCueTemplate", {
            role: title,
            company,
            when: deadline || t("kindDeadlineReminder"),
          })
        : tCues("newMatchCueTemplate", {
            role: title,
            company,
            score: finalScore !== null ? String(Math.round(finalScore)) : "80",
          });
    const res = await triggerAlertCue({
      type: item.kind === "deadline_reminder" ? "deadline" : "new_match",
      text: spoken,
      locale,
      userInitiated: true,
      speak: true,
    });
    if (!res.voiceAvailable) {
      const safeLoc = locale === "te" || locale === "hi" ? locale : "en";
      setVoiceFallbackNote(
        tCues("voiceUnavailableNote", { language: tCues(`localeName.${safeLoc}`) }),
      );
    }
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
                <p className="text-[14px] font-semibold text-text">{t("couldNotLoadTitle")}</p>
                <p className="mt-0.5 text-[14px] text-text-muted">{errorMsg}</p>
              </div>
            </div>
            <Button
              type="button"
              variant="outline"
              onClick={() => void reloadList()}
              className="min-h-[44px] shrink-0"
            >
              {tCommon("tryAgain")}
            </Button>
          </CardContent>
        </Card>
      );
    }

    if (visibleItems.length === 0) {
      return (
        <EmptyState
          title={activeTab === "unread" ? t("emptyUnreadTitle") : t("emptyAllTitle")}
          description={
            activeTab === "unread"
              ? t("emptyUnreadBody")
              : emailVerified
                ? t("verifiedEmptyBody")
                : t("unverifiedEmptyBody")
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
                  {t("viewAllAlerts")}
                </Button>
              ) : (
                <Button asChild variant="outline" className="min-h-[44px]">
                  <Link href="/matches">{t("browseMatches")}</Link>
                </Button>
              )}
              <Button asChild className="min-h-[44px]">
                <Link href="/settings">{t("notificationSettings")}</Link>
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
                {t("alertsCountLabel", { count: group.items.length })}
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
                                <Badge variant="accent">{t("unreadBadgeText")}</Badge>
                              ) : (
                                <span className="text-[12px] text-text-muted">{t("readBadgeText")}</span>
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
                                {t("digestHeading")}
                              </p>
                              {digestMatches.length > 0 ? (
                                <div className="space-y-1.5">
                                  <p className="text-[12px] font-medium uppercase tracking-[0.04em] text-text-muted">
                                    {t("digestNewMatches")}
                                  </p>
                                  <ul className="space-y-1.5">
                                    {digestMatches.map((entry, idx) => (
                                      <li
                                        key={entry.jobId ?? `m-${idx}`}
                                        className="flex flex-wrap items-center justify-between gap-2 rounded-[8px] bg-surface-muted px-3 py-2 text-[14px]"
                                      >
                                        <span lang="en" className="min-w-0 truncate font-medium text-text">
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
                                              {t("digestViewShort")}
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
                                    {t("digestDeadlinesHeading")}
                                  </p>
                                  <ul className="space-y-1.5">
                                    {digestDeadlines.map((entry, idx) => (
                                      <li
                                        key={entry.jobId ?? `d-${idx}`}
                                        className="flex flex-wrap items-center justify-between gap-2 rounded-[8px] bg-surface-muted px-3 py-2 text-[14px]"
                                      >
                                        <span lang="en" className="min-w-0 truncate font-medium text-text">
                                          {entry.title} ·{" "}
                                          <span className="font-normal text-text-muted">
                                            {entry.company}
                                          </span>
                                        </span>
                                        {entry.deadline ? (
                                          <span className="font-mono text-[12px] text-warning-text tabular-nums">
                                            {t("digestDueDate", { date: entry.deadline })}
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
                              <h3 lang="en" className="text-[16px] font-semibold leading-snug text-text">
                                {title || t("fallbackTitle")}
                              </h3>
                              <p className="text-[14px] text-text-muted">
                                {company ? <span lang="en">{company} · </span> : null}
                                {formatLocationLabel(payload, {
                                  remoteSuffix: tMatches("remoteSuffix"),
                                  remoteIndia: tMatches("remoteIndia"),
                                  indiaDefault: tMatches("indiaDefault"),
                                })}
                                {deadline ? ` · ${t("digestDueDate", { date: deadline })}` : ""}
                              </p>
                              {reasons.length > 0 ? (
                                <ul className="space-y-1 pt-1 text-[14px] leading-relaxed text-text-muted">
                                  {reasons.slice(0, 2).map((reason, idx) => {
                                    const classified = classifyMatchReason(reason);
                                    return (
                                      <li key={idx}>
                                        •{" "}
                                        {classified.kind === "deterministic"
                                          ? tMatches(
                                              `deterministicReasons.${classified.key}`,
                                              classified.params,
                                            )
                                          : classified.text}
                                      </li>
                                    );
                                  })}
                                </ul>
                              ) : null}
                              {item.kind === "saved_nudge" ? (
                                <p className="text-[14px] text-text-muted">{t("savedNudgeBody")}</p>
                              ) : null}
                              {item.kind === "application_followup" ? (
                                <p className="text-[14px] text-text-muted">{t("followupBody")}</p>
                              ) : null}
                            </div>
                          )}

                          <div className="flex flex-wrap items-center gap-2 pt-1">
                            {item.job_id ? (
                              <Button asChild size="sm" variant="outline" className="min-h-[44px]">
                                <Link href={`/jobs/${item.job_id}`}>
                                  {t("viewOpportunity")}
                                  <ArrowRight className="ml-1.5 h-4 w-4" aria-hidden="true" />
                                </Link>
                              </Button>
                            ) : item.kind === "daily_digest" ? (
                              <Button asChild size="sm" variant="outline" className="min-h-[44px]">
                                <Link href="/matches">
                                  {t("browseMatches")}
                                  <ArrowRight className="ml-1.5 h-4 w-4" aria-hidden="true" />
                                </Link>
                              </Button>
                            ) : (
                              <span className="inline-flex min-h-[44px] items-center text-[12px] text-text-muted">
                                {t("listingClosedNote")}
                              </span>
                            )}

                            {safeApplyUrl ? (
                              <Button asChild size="sm" variant="ghost" className="min-h-[44px]">
                                <a href={safeApplyUrl} target="_blank" rel="noopener noreferrer">
                                  {tCommon("applyDirectly")}
                                  <ExternalLink className="ml-1.5 h-4 w-4" aria-hidden="true" />
                                </a>
                              </Button>
                            ) : null}

                            <Button
                              type="button"
                              size="sm"
                              variant="ghost"
                              onClick={() => handleListenNotification(item)}
                              className="min-h-[44px]"
                            >
                              <Volume2 className="mr-1.5 h-4 w-4" aria-hidden="true" />
                              {tCues("listenButton")}
                            </Button>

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
                                {busyId === item.id ? t("markingBtn") : t("markRead")}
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
              {loadingMore ? tCommon("loading") : t("loadEarlierBtn")}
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
          <h1 tabIndex={-1} className="text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px] focus:outline-none">
            {t("pageTitle")}
          </h1>
          <p className="mt-1 text-[16px] text-text-muted">{t("pageSubtitle")}</p>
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
            {markingAll ? t("markingAllBtn") : t("markAllRead")}
          </Button>
          <Button asChild variant="outline" className="min-h-[44px]">
            <Link href="/settings">
              <SlidersHorizontal className="mr-2 h-4 w-4" aria-hidden="true" />
              {t("preferencesLink")}
            </Link>
          </Button>
        </div>
      </div>

      {voiceFallbackNote ? (
        <p
          role="status"
          className="rounded-[8px] border border-warning/30 bg-warning-soft px-3.5 py-2.5 text-[13px] text-warning-text"
        >
          {voiceFallbackNote}
        </p>
      ) : null}

      <Tabs
        value={activeTab}
        onValueChange={(val) => setActiveTab(val === "unread" ? "unread" : "all")}
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <TabsList>
            <TabsTrigger value="all" className="min-h-[40px] px-4">
              {t("tabAll", { count: items.length })}
            </TabsTrigger>
            <TabsTrigger value="unread" className="min-h-[40px] px-4">
              {t("tabUnread", { count: unreadCount })}
            </TabsTrigger>
          </TabsList>
          <span className="font-mono text-[12px] text-text-muted tabular-nums">
            {t("timezoneLabel", { tz: timezone })}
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
