"use client";

import { BookOpenCheck, ChevronDown, ChevronUp, Loader2, RefreshCw, Sparkles } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  apiClient,
  extractApiError,
  type InterviewPrepResponse,
  type TailoringFactPublic,
} from "@/lib/api-client";
import { TRACKER_STRINGS } from "@/lib/i18n/tracker-strings";
import { cn } from "@/lib/utils";

export function InterviewPrepPanel({
  jobId,
  autoLoad = false,
  compact = false,
}: {
  jobId: string;
  autoLoad?: boolean;
  compact?: boolean;
}) {
  const [prep, setPrep] = useState<InterviewPrepResponse | null>(null);
  const [loading, setLoading] = useState(autoLoad);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [openFactKey, setOpenFactKey] = useState<string | null>(null);

  const loadPrep = useCallback(
    async (refresh = false) => {
      setLoading(true);
      setErrorMsg(null);
      const { data, error, response } = await apiClient.GET("/api/v1/jobs/{job_id}/interview-prep", {
        params: {
          path: { job_id: jobId },
          query: refresh ? { refresh: true } : undefined,
        },
      });
      setLoading(false);
      if (error || !response.ok || !data) {
        const parsed = extractApiError(error, response.status);
        setErrorMsg(parsed.message);
        if (refresh) {
          toast.error(parsed.message);
        }
        return;
      }
      setPrep(data);
      if (refresh) {
        toast.success("Interview prep refreshed.");
      }
    },
    [jobId],
  );

  useEffect(() => {
    if (!autoLoad) return;
    let cancelled = false;
    void apiClient
      .GET("/api/v1/jobs/{job_id}/interview-prep", {
        params: { path: { job_id: jobId } },
      })
      .then(({ data, error, response }) => {
        if (cancelled) return;
        setLoading(false);
        if (error || !response.ok || !data) {
          setErrorMsg(extractApiError(error, response.status).message);
          return;
        }
        setPrep(data);
      });
    return () => {
      cancelled = true;
    };
  }, [autoLoad, jobId]);

  const factLookup = new Map<string, TailoringFactPublic>();
  if (prep) {
    for (const fact of prep.facts) {
      factLookup.set(fact.fact_id, fact);
    }
  }

  return (
    <Card className={cn(compact ? "border-0 shadow-none" : "")}>
      <CardHeader className={cn(compact ? "px-0 pt-0" : "")}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <CardTitle as="h2" className="flex flex-wrap items-center gap-2 text-[18px]">
              <BookOpenCheck className="h-5 w-5 text-accent" strokeWidth={1.75} aria-hidden="true" />
              <span>{TRACKER_STRINGS.prepSectionTitle}</span>
            </CardTitle>
            <CardDescription>{TRACKER_STRINGS.prepSectionSubtitle}</CardDescription>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {!prep ? (
              <Button
                type="button"
                size="sm"
                onClick={() => void loadPrep(false)}
                disabled={loading}
                className="min-h-[44px]"
              >
                {loading ? (
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                ) : (
                  <Sparkles className="h-4 w-4" aria-hidden="true" />
                )}
                <span>{TRACKER_STRINGS.prepLoadButton}</span>
              </Button>
            ) : (
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => void loadPrep(true)}
                disabled={loading}
                className="min-h-[44px]"
              >
                <RefreshCw className={cn("h-4 w-4", loading ? "animate-spin" : "")} aria-hidden="true" />
                <span>{TRACKER_STRINGS.prepRefreshButton}</span>
              </Button>
            )}
          </div>
        </div>
      </CardHeader>

      <CardContent className={cn("space-y-4 pt-4", compact ? "px-0 pb-0" : "")}>
        {loading && !prep ? (
          <div className="flex items-center gap-2 rounded-[10px] border border-border bg-surface-muted px-4 py-6 text-[14px] text-text-muted">
            <Loader2 className="h-4 w-4 animate-spin text-accent" aria-hidden="true" />
            <span>{TRACKER_STRINGS.prepLoadingMessage}</span>
          </div>
        ) : null}

        {errorMsg ? (
          <div
            role="alert"
            className="rounded-[10px] border border-danger/30 bg-danger-soft px-4 py-3 text-[14px] text-danger-text"
          >
            {errorMsg}
          </div>
        ) : null}

        {prep ? (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant={prep.used_fallback ? "neutral" : "accent"}>
                {prep.used_fallback ? TRACKER_STRINGS.prepOriginBank : TRACKER_STRINGS.prepOriginLlm}
              </Badge>
              {prep.cached ? (
                <Badge variant="neutral">{TRACKER_STRINGS.prepCachedBadge}</Badge>
              ) : null}
              <Badge variant="neutral" className="font-mono tabular-nums">
                {prep.questions.length} questions
              </Badge>
              {(prep.required_skills ?? []).slice(0, 6).map((skill) => (
                <Badge key={skill} variant="neutral">
                  {skill}
                </Badge>
              ))}
            </div>

            {prep.fallback_reason ? (
              <p className="rounded-[8px] border border-border bg-surface-muted px-3 py-2 text-[12px] text-text-muted">
                Offline fallback active ({prep.fallback_reason}). Every question still grounds directly
                in your confirmed profile facts.
              </p>
            ) : null}

            <ol className="space-y-3">
              {prep.questions.map((question, index) => {
                const factIds = question.fact_ids ?? [];
                return (
                  <li
                    key={`${index}-${question.question.slice(0, 24)}`}
                    className="rounded-[10px] border border-border bg-surface p-4 space-y-2.5"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-mono text-[12px] font-semibold text-accent tabular-nums">
                        Q{index + 1}
                      </span>
                      <Badge variant="neutral">
                        {TRACKER_STRINGS.prepCategories[question.category]}
                      </Badge>
                    </div>

                    <p className="text-[16px] font-semibold leading-snug text-text">
                      {question.question}
                    </p>

                    <p className="text-[14px] text-text-muted">
                      <span className="font-medium text-text">
                        {TRACKER_STRINGS.prepWhyAskedLabel}:{" "}
                      </span>
                      {question.why_asked}
                    </p>

                    {question.key_points && question.key_points.length > 0 ? (
                      <div className="space-y-1">
                        <p className="text-[12px] font-medium text-text-muted">
                          {TRACKER_STRINGS.prepKeyPointsLabel}
                        </p>
                        <ul className="list-disc space-y-1 pl-5 text-[14px] text-text">
                          {question.key_points.map((pt, ptIdx) => (
                            <li key={ptIdx}>{pt}</li>
                          ))}
                        </ul>
                      </div>
                    ) : null}

                    {factIds.length > 0 ? (
                      <div className="space-y-2 pt-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-[12px] font-medium text-text-muted">
                            {TRACKER_STRINGS.prepEvidenceHeading}:
                          </span>
                          {factIds.map((factId) => {
                            const toggleKey = `${index}:${factId}`;
                            const expanded = openFactKey === toggleKey;
                            const fact = factLookup.get(factId);
                            return (
                              <button
                                key={factId}
                                type="button"
                                onClick={() => setOpenFactKey(expanded ? null : toggleKey)}
                                className={cn(
                                  "inline-flex min-h-[32px] items-center gap-1 rounded-full border px-2.5 py-0.5 font-mono text-[12px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                                  expanded
                                    ? "border-accent bg-accent-soft text-accent"
                                    : "border-border bg-surface-muted text-text hover:border-accent/50",
                                )}
                              >
                                <span>{fact ? fact.title : factId}</span>
                                {expanded ? (
                                  <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                                ) : (
                                  <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                                )}
                              </button>
                            );
                          })}
                        </div>

                        {factIds.map((factId) => {
                          const toggleKey = `${index}:${factId}`;
                          if (openFactKey !== toggleKey) return null;
                          const fact = factLookup.get(factId);
                          if (!fact) return null;
                          return (
                            <div
                              key={toggleKey}
                              className="rounded-[8px] border border-accent/25 bg-accent-soft/40 p-3 text-[14px]"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <span className="font-semibold text-text">
                                  {fact.category} · {fact.title}
                                </span>
                                <span className="font-mono text-[12px] text-text-muted">
                                  {fact.fact_id}
                                </span>
                              </div>
                              <p className="mt-1 text-text">{fact.text}</p>
                              {fact.evidence ? (
                                <p className="mt-1 border-l-2 border-accent pl-2 text-[12px] text-text-muted">
                                  Resume evidence: {fact.evidence}
                                </p>
                              ) : null}
                            </div>
                          );
                        })}
                      </div>
                    ) : null}
                  </li>
                );
              })}
            </ol>
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}
