"use client";

import { AlertCircle, CheckCircle2, ExternalLink, RefreshCw, ShieldAlert, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useCallback, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  apiClient,
  extractApiError,
  type AdminAuditLogListResponse,
  type AdminFlagItemPublic,
  type AdminFlagListResponse,
  type AdminOverviewResponse,
  type FlagReason,
} from "@/lib/api-client";
import { ADMIN_STRINGS, TRACKER_STRINGS } from "@/lib/i18n/tracker-strings";
import { getSafeExternalUrl } from "@/lib/job-format";
import { cn } from "@/lib/utils";

type FlagFilter = "open" | "resolved" | "dismissed" | "all";
type ResolveAction = "deactivate_job" | "flag_bad_link" | "dismiss_flag" | "resolve_only";

function formatUtcStamp(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(d);
}

export function AdminWorkspace({
  restricted = false,
  initialOverview = null,
  initialFlags = null,
  initialAuditLogs = null,
  initialErrorMessage = null,
}: {
  restricted?: boolean;
  initialOverview?: AdminOverviewResponse | null;
  initialFlags?: AdminFlagListResponse | null;
  initialAuditLogs?: AdminAuditLogListResponse | null;
  initialErrorMessage?: string | null;
}) {
  const [overview, setOverview] = useState<AdminOverviewResponse | null>(initialOverview);
  const [flags, setFlags] = useState<AdminFlagItemPublic[]>(initialFlags?.items ?? []);
  const [auditLogs, setAuditLogs] = useState(initialAuditLogs?.items ?? []);
  const [flagFilter, setFlagFilter] = useState<FlagFilter>("open");
  const [eventFilter, setEventFilter] = useState<string>("");
  const [loadingFlags, setLoadingFlags] = useState(false);
  const [loadingAudit, setLoadingAudit] = useState(false);
  const [busyFlagId, setBusyFlagId] = useState<string | null>(null);
  const [noteByFlagId, setNoteByFlagId] = useState<Record<string, string>>({});

  // Direct moderation form
  const [directJobId, setDirectJobId] = useState("");
  const [directReason, setDirectReason] = useState<FlagReason>("expired");
  const [directDeactivate, setDirectDeactivate] = useState(true);
  const [directNote, setDirectNote] = useState("");
  const [directBusy, setDirectBusy] = useState(false);

  const loadFlags = useCallback(async (status: FlagFilter) => {
    setFlagFilter(status);
    setLoadingFlags(true);
    const { data, error, response } = await apiClient.GET("/api/v1/admin/flags", {
      params: { query: { status, limit: 50, offset: 0 } },
    });
    setLoadingFlags(false);
    if (error || !response.ok || !data) {
      toast.error(extractApiError(error, response.status).message);
      return;
    }
    setFlags(data.items);
  }, []);

  const loadAuditLogs = useCallback(async (eventName: string) => {
    setLoadingAudit(true);
    const trimmed = eventName.trim();
    const { data, error, response } = await apiClient.GET("/api/v1/admin/audit-logs", {
      params: { query: { event: trimmed || undefined, limit: 50, offset: 0 } },
    });
    setLoadingAudit(false);
    if (error || !response.ok || !data) {
      toast.error(extractApiError(error, response.status).message);
      return;
    }
    setAuditLogs(data.items);
  }, []);

  const refreshOverview = useCallback(async () => {
    const { data, response } = await apiClient.GET("/api/v1/admin/overview");
    if (data && response.ok) {
      setOverview(data);
    }
  }, []);

  async function handleResolveFlag(flagId: string, action: ResolveAction) {
    setBusyFlagId(flagId);
    const noteText = (noteByFlagId[flagId] ?? "").trim();
    const { error, response } = await apiClient.POST("/api/v1/admin/flags/{flag_id}/resolve", {
      params: { path: { flag_id: flagId } },
      body: { action, note: noteText || null },
    });
    setBusyFlagId(null);

    if (error || !response.ok) {
      toast.error(extractApiError(error, response.status).message);
      return;
    }
    toast.success("Flag moderated.");
    await Promise.all([loadFlags(flagFilter), refreshOverview(), loadAuditLogs(eventFilter)]);
  }

  async function handleDirectFlag(e: React.FormEvent) {
    e.preventDefault();
    const trimmedId = directJobId.trim();
    if (!trimmedId) {
      toast.error("Enter a valid shared job UUID.");
      return;
    }
    setDirectBusy(true);
    const { error, response } = await apiClient.POST("/api/v1/admin/jobs/{job_id}/flag", {
      params: { path: { job_id: trimmedId } },
      body: {
        reason: directReason,
        deactivate: directDeactivate,
        note: directNote.trim() || null,
      },
    });
    setDirectBusy(false);

    if (error || !response.ok) {
      toast.error(extractApiError(error, response.status).message);
      return;
    }
    toast.success("Shared job moderation applied.");
    setDirectJobId("");
    setDirectNote("");
    await Promise.all([loadFlags(flagFilter), refreshOverview(), loadAuditLogs(eventFilter)]);
  }

  if (restricted) {
    return (
      <div className="mx-auto w-full max-w-3xl px-4 py-10 sm:px-6">
        <Card className="border-danger/30 bg-danger-soft">
          <CardContent className="space-y-4 p-6">
            <div className="flex items-start gap-3 text-danger-text">
              <ShieldAlert className="mt-0.5 h-6 w-6 shrink-0" aria-hidden="true" />
              <div className="space-y-1">
                <h1 className="text-[20px] font-semibold">{ADMIN_STRINGS.restrictedTitle}</h1>
                <p className="text-[14px]">{ADMIN_STRINGS.restrictedBody}</p>
              </div>
            </div>
            <Button asChild size="sm" variant="outline" className="min-h-[44px]">
              <Link href="/dashboard">{ADMIN_STRINGS.backToDashboard}</Link>
            </Button>
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <div className="mx-auto w-full max-w-[1360px] space-y-6 px-4 py-6 sm:px-6 lg:px-8">
      <div className="space-y-2">
        <h1 className="flex items-center gap-2.5 text-[24px] font-semibold tracking-[-0.02em] text-text sm:text-[30px]">
          <ShieldCheck className="h-6 w-6 shrink-0 text-accent" strokeWidth={1.75} aria-hidden="true" />
          <span>{ADMIN_STRINGS.pageTitle}</span>
        </h1>
        <p className="text-[14px] text-text-muted sm:text-[16px]">{ADMIN_STRINGS.pageSubtitle}</p>
        <div
          role="note"
          className="flex items-center gap-2 rounded-[10px] border border-accent/25 bg-accent-soft/50 px-3.5 py-2.5 text-[14px] text-text"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0 text-accent" aria-hidden="true" />
          <span>{ADMIN_STRINGS.zeroPiiBanner}</span>
        </div>
      </div>

      {initialErrorMessage ? (
        <Card className="border-danger/30 bg-danger-soft">
          <CardContent className="flex items-center gap-2.5 p-4 text-danger-text">
            <AlertCircle className="h-5 w-5 shrink-0" aria-hidden="true" />
            <span className="text-[14px]">{initialErrorMessage}</span>
          </CardContent>
        </Card>
      ) : null}

      {/* Overview Metrics */}
      {overview ? (
        <section aria-label="System overview" className="space-y-4">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            <Card>
              <CardContent className="p-4">
                <p className="text-[12px] text-text-muted">{ADMIN_STRINGS.kpiSharedJobs}</p>
                <p className="mt-1 font-mono text-[24px] font-semibold tabular-nums">
                  {overview.total_shared_jobs}
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-4">
                <p className="text-[12px] text-text-muted">{ADMIN_STRINGS.kpiActiveJobs}</p>
                <p className="mt-1 font-mono text-[24px] font-semibold text-success-text tabular-nums">
                  {overview.active_shared_jobs}
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-4">
                <p className="text-[12px] text-text-muted">{ADMIN_STRINGS.kpiOpenFlags}</p>
                <p className="mt-1 font-mono text-[24px] font-semibold text-warning-text tabular-nums">
                  {overview.open_flags_count}
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-4">
                <p className="text-[12px] text-text-muted">{ADMIN_STRINGS.kpiResolvedFlags}</p>
                <p className="mt-1 font-mono text-[24px] font-semibold tabular-nums">
                  {overview.resolved_flags_count}
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-4">
                <p className="text-[12px] text-text-muted">{ADMIN_STRINGS.kpiCandidates}</p>
                <p className="mt-1 font-mono text-[24px] font-semibold tabular-nums">
                  {overview.total_candidates}
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-4">
                <p className="text-[12px] text-text-muted">{ADMIN_STRINGS.kpiAdmins}</p>
                <p className="mt-1 font-mono text-[24px] font-semibold tabular-nums">
                  {overview.total_admins}
                </p>
              </CardContent>
            </Card>
          </div>

          {(overview.jobs_by_source ?? []).length > 0 ? (
            <div className="flex flex-wrap items-center gap-2">
              {(overview.jobs_by_source ?? []).map((src) => (
                <Badge
                  key={`${src.source_kind}:${src.source_label}`}
                  variant="neutral"
                  className="font-mono tabular-nums"
                >
                  {src.source_label}: {src.active_count}/{src.active_count + src.inactive_count}
                </Badge>
              ))}
            </div>
          ) : null}
        </section>
      ) : null}

      {/* Moderation Queue + Direct Moderation */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <CardTitle as="h2">{ADMIN_STRINGS.flagsQueueTitle}</CardTitle>
              <div className="flex flex-wrap gap-1.5">
                {(["open", "resolved", "dismissed", "all"] as const).map((status) => (
                  <Button
                    key={status}
                    type="button"
                    size="sm"
                    variant={flagFilter === status ? "primary" : "outline"}
                    onClick={() => void loadFlags(status)}
                    disabled={loadingFlags}
                    className="min-h-[44px]"
                  >
                    {ADMIN_STRINGS.flagsFilterLabels[status]}
                  </Button>
                ))}
              </div>
            </div>
          </CardHeader>

          <CardContent className="space-y-3 pt-4">
            {flags.length === 0 ? (
              <p className="rounded-[10px] border border-dashed border-border p-6 text-center text-[14px] text-text-muted">
                {ADMIN_STRINGS.flagsEmpty}
              </p>
            ) : (
              flags.map((flag) => {
                const safeApply = getSafeExternalUrl(flag.apply_url);
                const isBusy = busyFlagId === flag.id;
                return (
                  <div
                    key={flag.id}
                    data-testid={`admin-flag-${flag.id}`}
                    className="space-y-3 rounded-[10px] border border-border bg-surface p-4"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 space-y-1">
                        <p className="text-[16px] font-semibold text-text">{flag.job_title}</p>
                        <p className="text-[14px] text-text-muted">
                          {flag.company} · {flag.source_label}
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge variant="warning">{flag.reason}</Badge>
                        <Badge variant={flag.job_is_active ? "success" : "danger"}>
                          {flag.job_is_active ? "Active" : "Deactivated"}
                        </Badge>
                        <Badge variant={flag.status === "open" ? "accent" : "neutral"}>
                          {flag.status}
                        </Badge>
                      </div>
                    </div>

                    {flag.details_sanitized ? (
                      <p className="rounded-[8px] bg-surface-muted px-3 py-2 text-[14px] text-text">
                        {flag.details_sanitized}
                      </p>
                    ) : null}

                    <div className="flex flex-wrap items-center gap-3 text-[12px] text-text-muted">
                      <span className="font-mono">Job: {flag.job_id}</span>
                      {safeApply ? (
                        <a
                          href={safeApply}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 font-medium text-accent hover:underline"
                        >
                          <span>Check URL</span>
                          <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                        </a>
                      ) : null}
                    </div>

                    {flag.status === "open" ? (
                      <div className="space-y-2 border-t border-border pt-3">
                        <input
                          type="text"
                          value={noteByFlagId[flag.id] ?? ""}
                          onChange={(e) =>
                            setNoteByFlagId((prev) => ({ ...prev, [flag.id]: e.target.value }))
                          }
                          placeholder={ADMIN_STRINGS.flagActionNotePlaceholder}
                          aria-label={`Moderator note for ${flag.job_title}`}
                          className="h-11 w-full rounded-[8px] border border-border bg-surface px-3 text-[14px] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                        />
                        <div className="flex flex-wrap gap-2">
                          <Button
                            type="button"
                            size="sm"
                            variant="danger"
                            disabled={isBusy}
                            onClick={() => void handleResolveFlag(flag.id, "deactivate_job")}
                            className="min-h-[44px]"
                          >
                            {ADMIN_STRINGS.resolveActions.deactivate_job}
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            disabled={isBusy}
                            onClick={() => void handleResolveFlag(flag.id, "flag_bad_link")}
                            className="min-h-[44px]"
                          >
                            {ADMIN_STRINGS.resolveActions.flag_bad_link}
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant="ghost"
                            disabled={isBusy}
                            onClick={() => void handleResolveFlag(flag.id, "dismiss_flag")}
                            className="min-h-[44px]"
                          >
                            {ADMIN_STRINGS.resolveActions.dismiss_flag}
                          </Button>
                        </div>
                      </div>
                    ) : flag.resolution_action ? (
                      <p className="text-[12px] text-text-muted">
                        Action: {flag.resolution_action}
                        {flag.resolution_note ? ` — ${flag.resolution_note}` : ""}
                      </p>
                    ) : null}
                  </div>
                );
              })
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle as="h2">{ADMIN_STRINGS.directFlagTitle}</CardTitle>
            <CardDescription>{ADMIN_STRINGS.directFlagSubtitle}</CardDescription>
          </CardHeader>
          <CardContent className="pt-4">
            <form onSubmit={handleDirectFlag} className="space-y-4">
              <div>
                <label htmlFor="direct-job-id" className="block text-[14px] font-medium text-text">
                  {ADMIN_STRINGS.directFlagJobIdLabel}
                </label>
                <input
                  id="direct-job-id"
                  type="text"
                  value={directJobId}
                  onChange={(e) => setDirectJobId(e.target.value)}
                  placeholder="00000000-0000-0000-0000-000000000000"
                  className="mt-1.5 h-11 w-full rounded-[8px] border border-border bg-surface px-3 font-mono text-[14px] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                />
              </div>

              <div>
                <label htmlFor="direct-reason" className="block text-[14px] font-medium text-text">
                  {TRACKER_STRINGS.flagReasonLabel}
                </label>
                <select
                  id="direct-reason"
                  value={directReason}
                  onChange={(e) => setDirectReason(e.target.value as FlagReason)}
                  className="mt-1.5 h-11 w-full rounded-[8px] border border-border bg-surface px-3 text-[14px] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  {TRACKER_STRINGS.flagReasons.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              <label className="flex min-h-[44px] cursor-pointer items-center gap-2.5 text-[14px] text-text">
                <input
                  type="checkbox"
                  checked={directDeactivate}
                  onChange={(e) => setDirectDeactivate(e.target.checked)}
                  className="h-4 w-4 rounded border-border accent-accent"
                />
                <span>{ADMIN_STRINGS.directFlagDeactivateLabel}</span>
              </label>

              <div>
                <label htmlFor="direct-note" className="block text-[14px] font-medium text-text">
                  Moderator note
                </label>
                <input
                  id="direct-note"
                  type="text"
                  value={directNote}
                  onChange={(e) => setDirectNote(e.target.value)}
                  placeholder={ADMIN_STRINGS.flagActionNotePlaceholder}
                  className="mt-1.5 h-11 w-full rounded-[8px] border border-border bg-surface px-3 text-[14px] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                />
              </div>

              <Button type="submit" disabled={directBusy} className="min-h-[44px] w-full">
                {ADMIN_STRINGS.directFlagSubmit}
              </Button>
            </form>
          </CardContent>
        </Card>
      </div>

      {/* Read-Only Audit Log */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <CardTitle as="h2">{ADMIN_STRINGS.auditLogTitle}</CardTitle>
            <div className="flex flex-wrap items-center gap-2">
              <label htmlFor="audit-event-filter" className="sr-only">
                {ADMIN_STRINGS.auditFilterLabel}
              </label>
              <input
                id="audit-event-filter"
                type="text"
                value={eventFilter}
                onChange={(e) => setEventFilter(e.target.value)}
                placeholder="Filter event (e.g. admin_flag_resolved)"
                className="h-11 rounded-[8px] border border-border bg-surface px-3 text-[14px] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => void loadAuditLogs(eventFilter)}
                disabled={loadingAudit}
                className="min-h-[44px]"
              >
                <RefreshCw className={cn("h-4 w-4", loadingAudit ? "animate-spin" : "")} aria-hidden="true" />
                <span>Apply</span>
              </Button>
            </div>
          </div>
        </CardHeader>

        <CardContent className="pt-4">
          {auditLogs.length === 0 ? (
            <p className="rounded-[10px] border border-dashed border-border p-6 text-center text-[14px] text-text-muted">
              {ADMIN_STRINGS.auditEmpty}
            </p>
          ) : (
            <div
              tabIndex={0}
              role="region"
              aria-label={ADMIN_STRINGS.auditLogTitle}
              className="overflow-x-auto rounded-[8px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <table className="w-full min-w-[640px] border-collapse text-left text-[14px]">
                <thead>
                  <tr className="border-b border-border text-[12px] uppercase tracking-[0.04em] text-text-muted">
                    <th className="py-2 pr-4 font-medium">{ADMIN_STRINGS.auditHeaders.when}</th>
                    <th className="py-2 px-3 font-medium">{ADMIN_STRINGS.auditHeaders.event}</th>
                    <th className="py-2 px-3 font-medium">{ADMIN_STRINGS.auditHeaders.actor}</th>
                    <th className="py-2 pl-3 font-medium">{ADMIN_STRINGS.auditHeaders.meta}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {auditLogs.map((row) => (
                    <tr key={row.id}>
                      <td className="whitespace-nowrap py-2.5 pr-4 font-mono text-[12px] text-text-muted">
                        {formatUtcStamp(row.created_at)}
                      </td>
                      <td className="py-2.5 px-3">
                        <Badge variant="neutral" className="font-mono">
                          {row.event}
                        </Badge>
                      </td>
                      <td className="py-2.5 px-3 font-mono text-[12px] text-text-muted">
                        {row.user_id ? row.user_id.slice(0, 8) : "system"}
                      </td>
                      <td className="py-2.5 pl-3 font-mono text-[12px] text-text">
                        {JSON.stringify(row.meta_json ?? {})}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
