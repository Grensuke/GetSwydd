"use client";

import {
  AlertCircle,
  CheckCircle2,
  Copy,
  Download,
  FileCheck2,
  FileText,
  HelpCircle,
  Loader2,
  PlusCircle,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  apiClient,
  extractApiError,
  type TailoredDocumentPublic,
  type TailoringFactPublic,
  type VerifiedTailoredLinePublic,
} from "@/lib/api-client";
import { formatApiError } from "@/lib/i18n/errors";
import { formatLocalizedNumber } from "@/lib/i18n/format";

export interface TailoringPanelProps {
  jobId: string;
}

function downloadBlob(filename: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}

function downloadPlainFile(filename: string, content: string, mimeType: string) {
  downloadBlob(filename, new Blob([content], { type: mimeType }));
}

function formatResetTimestamp(isoStr: string | null | undefined): string {
  if (!isoStr) return "midnight UTC";
  try {
    const dt = new Date(isoStr);
    if (Number.isNaN(dt.getTime())) return "midnight UTC";
    return dt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", timeZoneName: "short" });
  } catch {
    return "midnight UTC";
  }
}

function EvidenceDrawer({
  drawerTestId,
  factIds,
  factMap,
}: {
  drawerTestId: string;
  factIds: string[];
  factMap: Map<string, TailoringFactPublic>;
}) {
  const t = useTranslations("tailoring");
  const linkedFacts = Array.from(new Set(factIds))
    .map((fid) => factMap.get(fid))
    .filter((f): f is TailoringFactPublic => Boolean(f));

  if (linkedFacts.length === 0) return null;

  return (
    <div
      data-testid={drawerTestId}
      className="space-y-2 rounded-[8px] border border-border bg-surface p-2.5 text-[12px]"
    >
      {linkedFacts.map((fact) => (
        <div
          key={fact.fact_id}
          className="space-y-1 border-b border-border/60 pb-1.5 last:border-0 last:pb-0"
        >
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-mono text-[12px] font-semibold text-accent">{fact.fact_id}</span>
            <span className="font-medium text-text">{fact.title}</span>
          </div>
          <p className="text-text-muted">
            <strong className="text-text">{t("confirmedFactLabel")}</strong>{" "}
            <span lang="en">{fact.text}</span>
          </p>
          <p className="text-text-muted">
            <strong className="text-text">{t("resumeSnippetLabel")}</strong>{" "}
            <span lang="en">{fact.evidence}</span>
          </p>
        </div>
      ))}
    </div>
  );
}

function BlockTraceabilityChip({
  blockKey,
  factIds,
  factMap,
  expandedKey,
  onToggleExpand,
}: {
  blockKey: string;
  factIds: string[];
  factMap: Map<string, TailoringFactPublic>;
  expandedKey: string | null;
  onToggleExpand: (key: string) => void;
}) {
  const t = useTranslations("tailoring");
  const isOpen = expandedKey === blockKey;
  const effectiveIds = factIds.length > 0 ? factIds : [];
  if (effectiveIds.length === 0) return null;

  return (
    <div className="space-y-2">
      <button
        type="button"
        onClick={() => onToggleExpand(blockKey)}
        aria-expanded={isOpen}
        data-testid={`evidence-chip-${blockKey}`}
        className="inline-flex min-h-[30px] items-center gap-1.5 rounded-full border border-border bg-surface px-2.5 py-1 text-[12px] font-medium text-accent transition-colors hover:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
      >
        <FileCheck2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span>
          {isOpen
            ? t("evidenceHideLabel")
            : t("profileBlockChipCount", { count: effectiveIds.length })}
        </span>
      </button>
      {isOpen ? (
        <EvidenceDrawer
          drawerTestId={`evidence-drawer-${blockKey}`}
          factIds={effectiveIds}
          factMap={factMap}
        />
      ) : null}
    </div>
  );
}

function CitedLineCard({
  line,
  lineKey,
  factMap,
  expandedKey,
  onToggleExpand,
}: {
  line: VerifiedTailoredLinePublic;
  lineKey: string;
  factMap: Map<string, TailoringFactPublic>;
  expandedKey: string | null;
  onToggleExpand: (key: string) => void;
}) {
  const t = useTranslations("tailoring");
  const isOpen = expandedKey === lineKey;
  const origin = line.line_origin ?? (line.fallback_verbatim ? "verbatim" : "rewritten");

  return (
    <div className="space-y-2 rounded-[10px] border border-border bg-surface-muted p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p lang="en" className="min-w-0 flex-1 break-words text-[13px] leading-[1.55] text-text">
          {line.text}
        </p>
        <div className="flex flex-wrap items-center gap-1.5">
          {origin === "rewritten" ? (
            <Badge variant="accent">{t("rewrittenBadge")}</Badge>
          ) : (
            <Badge variant="neutral">{t("verbatimBadge")}</Badge>
          )}
          <button
            type="button"
            onClick={() => onToggleExpand(lineKey)}
            aria-expanded={isOpen}
            data-testid={`evidence-chip-${lineKey}`}
            className="inline-flex min-h-[32px] items-center gap-1 rounded-full border border-border bg-surface px-2.5 py-1 text-[12px] font-medium text-accent transition-colors hover:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <FileCheck2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>
              {isOpen
                ? t("evidenceHideLabel")
                : t("evidenceChipCount", { count: line.fact_ids.length })}
            </span>
          </button>
        </div>
      </div>

      {isOpen ? (
        <EvidenceDrawer
          drawerTestId={`evidence-drawer-${lineKey}`}
          factIds={line.fact_ids}
          factMap={factMap}
        />
      ) : null}
    </div>
  );
}

export function TailoringPanel({ jobId }: TailoringPanelProps) {
  const t = useTranslations("tailoring");
  const tCommon = useTranslations("common");
  const tErr = useTranslations("errors");
  const locale = useLocale();
  const [loading, setLoading] = useState(true);
  const [doc, setDoc] = useState<TailoredDocumentPublic | null>(null);
  const [dailyUsed, setDailyUsed] = useState(0);
  const [dailyLimit, setDailyLimit] = useState(10);
  const [poolRemaining, setPoolRemaining] = useState<number>(20_000);
  const [poolLimit, setPoolLimit] = useState<number>(20_000);
  const [poolResetAt, setPoolResetAt] = useState<string | null>(null);
  const [poolExhausted, setPoolExhausted] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [exportingKey, setExportingKey] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [expandedEvidenceKey, setExpandedEvidenceKey] = useState<string | null>(null);
  const [showCalcPopover, setShowCalcPopover] = useState(false);

  useEffect(() => {
    let active = true;
    void apiClient
      .GET("/api/v1/jobs/{job_id}/tailor", {
        params: { path: { job_id: jobId } },
      })
      .then(({ data, error, response }) => {
        if (!active) return;
        setLoading(false);
        if (error || !response.ok || !data) {
          return;
        }
        setDailyUsed(data.daily_used);
        setDailyLimit(data.daily_limit);
        setPoolRemaining(data.pool_remaining_tokens ?? 20_000);
        setPoolLimit(data.pool_daily_limit ?? 20_000);
        setPoolResetAt(data.pool_reset_at ?? null);
        setPoolExhausted(Boolean(data.pool_exhausted));
        setDoc(data.document ?? null);
      });
    return () => {
      active = false;
    };
  }, [jobId]);

  async function handleTailor(forceRefresh = false) {
    setGenerating(true);
    setErrorMsg(null);
    setErrorCode(null);
    const { data, error, response } = await apiClient.POST("/api/v1/jobs/{job_id}/tailor", {
      params: { path: { job_id: jobId } },
      body: { force_refresh: forceRefresh },
    });
    setGenerating(false);

    if (error || !response.ok || !data) {
      const parsed = extractApiError(error, response.status);
      const errText = tErr(formatApiError(parsed.code, response.status));
      setErrorMsg(parsed.code === "TAILORING_REQUIRES_CONFIRMED_PROFILE" ? t("requiresConfirmedProfileHint") : errText);
      setErrorCode(parsed.code);
      toast.error(errText);
      return;
    }

    setDoc(data);
    if (typeof data.pool_remaining_tokens === "number") {
      setPoolRemaining(data.pool_remaining_tokens);
    }
    if (typeof data.pool_daily_limit === "number") {
      setPoolLimit(data.pool_daily_limit);
    }
    if (data.pool_reset_at !== undefined) {
      setPoolResetAt(data.pool_reset_at ?? null);
    }
    setPoolExhausted(Boolean(data.pool_exhausted));

    if (!data.cached) {
      setDailyUsed((u) => Math.min(dailyLimit, u + 1));
    }
    toast.success(t("generatedToast"));
  }

  async function handleCopyText(value: string, successToast: string) {
    try {
      await navigator.clipboard.writeText(value);
      toast.success(successToast);
    } catch {
      toast.error(t("clipboardErrorToast"));
    }
  }

  function handleDownload(ext: "md" | "txt") {
    if (!doc) return;
    const baseText =
      ext === "md"
        ? `${doc.resume_markdown}\n\n---\n\n## Cover Letter\n\n${doc.cover_letter_full_text}\n`
        : `${doc.resume_text}\n\n---\n\nCOVER LETTER\n\n${doc.cover_letter_full_text}\n`;
    downloadPlainFile(
      `getswydd-tailored-${doc.job_id.slice(0, 8)}.${ext}`,
      baseText,
      ext === "md" ? "text/markdown;charset=utf-8" : "text/plain;charset=utf-8",
    );
    toast.success(t("downloadedToast", { ext: `.${ext}` }));
  }

  async function handleBinaryExport(fmt: "docx" | "pdf", docKind: "resume" | "cover_letter") {
    if (!doc) return;
    const key = `${docKind}-${fmt}`;
    setExportingKey(key);
    try {
      const res = await fetch(
        `/api/v1/jobs/${encodeURIComponent(doc.job_id)}/tailor/export?format=${fmt}&doc=${docKind}`,
        { credentials: "include" },
      );
      if (!res.ok) {
        toast.error(t("exportFailedToast"));
        return;
      }
      const blob = await res.blob();
      const cd = res.headers.get("content-disposition") ?? "";
      const match = cd.match(/filename="([^"]+)"/i);
      const fallbackSlug = docKind === "resume" ? "resume" : "cover-letter";
      const filename = match?.[1] || `getswydd-${fallbackSlug}-${doc.job_id.slice(0, 8)}.${fmt}`;
      downloadBlob(filename, blob);
      toast.success(t("downloadedToast", { ext: `.${fmt}` }));
    } catch {
      toast.error(t("exportFailedToast"));
    } finally {
      setExportingKey(null);
    }
  }

  const factMap = new Map<string, TailoringFactPublic>();
  if (doc) {
    for (const f of doc.facts) {
      factMap.set(f.fact_id, f);
    }
  }

  function toggleEvidence(key: string) {
    setExpandedEvidenceKey((cur) => (cur === key ? null : key));
  }

  const sr = doc?.structured_resume ?? null;
  const effectivePoolExhausted = poolExhausted || Boolean(doc?.pool_exhausted);
  const effectiveResetLabel = formatResetTimestamp(doc?.pool_reset_at ?? poolResetAt);
  const disableRegenerate = generating || loading || (Boolean(doc) && effectivePoolExhausted);

  const newlyMatchedSet = new Set(
    (doc?.newly_matched_keywords ?? []).map((k) => k.toLowerCase()),
  );
  const existingMatchedAfter = (doc?.matched_keywords_after ?? []).filter(
    (k) => !newlyMatchedSet.has(k.toLowerCase()),
  );
  const reqMissingSet = new Set(
    (doc?.missing_required_after ?? []).map((k) => k.toLowerCase()),
  );

  return (
    <Card data-testid="tailoring-panel">
      <CardHeader className="space-y-2">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1 space-y-1">
            <CardTitle className="flex flex-wrap items-center gap-2 text-[18px]">
              <Sparkles className="h-4 w-4 shrink-0 text-accent" aria-hidden="true" />
              <span>{t("sectionTitle")}</span>
              {locale !== "en" ? (
                <Badge variant="neutral">{tCommon("generatedInEnglish")}</Badge>
              ) : null}
            </CardTitle>
            <CardDescription className="text-[13px] leading-[1.5]">
              {t("sectionSubtitle")}
            </CardDescription>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="neutral" className="tabular-nums">
              {t("quotaStatus", { used: dailyUsed, limit: dailyLimit })}
            </Badge>
            <Badge
              variant={effectivePoolExhausted ? "warning" : "neutral"}
              className="tabular-nums"
              data-testid="pool-remaining-badge"
            >
              {t("poolStatus", {
                remaining: formatLocalizedNumber(
                  doc?.pool_remaining_tokens ?? poolRemaining,
                  locale,
                ),
                limit: formatLocalizedNumber(doc?.pool_daily_limit ?? poolLimit, locale),
              })}
            </Badge>
            <Button
              type="button"
              onClick={() => void handleTailor(Boolean(doc))}
              disabled={disableRegenerate}
              title={
                Boolean(doc) && effectivePoolExhausted
                  ? t("poolPausedBanner", { resetLabel: effectiveResetLabel })
                  : undefined
              }
              className="min-h-[44px]"
              data-testid="tailor-generate-button"
            >
              {generating ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  <span>{t("generatingButton")}</span>
                </>
              ) : Boolean(doc) && effectivePoolExhausted ? (
                <span>{t("regeneratePausedLabel")}</span>
              ) : (
                <span>
                  {doc ? t("regenerateButton") : t("tailorButton")}
                </span>
              )}
            </Button>
          </div>
        </div>
      </CardHeader>

      <CardContent className="space-y-5">
        {loading ? (
          <div role="status" className="space-y-2" aria-label={t("loadingLabel")}>
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-24 w-full" />
          </div>
        ) : null}

        {effectivePoolExhausted ? (
          <div
            role="status"
            data-testid="pool-exhausted-banner"
            className="flex items-start gap-2.5 rounded-[10px] border border-border bg-warning-soft px-3.5 py-2.5 text-[13px] text-warning-text"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <p>
              {doc?.fallback_reason?.startsWith("AI rewriting is paused until")
                ? doc.fallback_reason
                : t("poolPausedBanner", { resetLabel: effectiveResetLabel })}
            </p>
          </div>
        ) : null}

        {errorMsg ? (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-[10px] border border-danger bg-danger-soft px-3.5 py-2.5 text-[13px] text-danger-text"
          >
            <div className="flex min-w-0 flex-1 items-start gap-2">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{errorMsg}</span>
            </div>
            {errorCode === "TAILORING_REQUIRES_CONFIRMED_PROFILE" ? (
              <Button asChild size="sm" variant="outline" className="min-h-[36px]">
                <Link href="/profile">{t("goToProfileLabel")}</Link>
              </Button>
            ) : null}
          </div>
        ) : null}

        {!loading && !doc && !errorMsg ? (
          <p className="rounded-[10px] border border-border bg-surface-muted px-3.5 py-3 text-[13px] leading-[1.55] text-text-muted">
            {t("readyEmptyPrompt")}
          </p>
        ) : null}

        {doc ? (
          <div className="space-y-5" data-testid="tailoring-result">
            {doc.no_improvement_possible ? (
              <div
                role="status"
                data-testid="no-improvement-banner"
                className="flex items-start gap-2.5 rounded-[10px] border border-border bg-warning-soft px-3.5 py-2.5 text-[13px] text-warning-text"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <div className="min-w-0">
                  <p className="font-semibold">{t("noImprovementTitle")}</p>
                  <p>
                    {doc.status_message || t("noImprovementMissingRequired")}
                  </p>
                </div>
              </div>
            ) : null}

            {!effectivePoolExhausted && doc.used_fallback && doc.fallback_reason ? (
              <div
                role="status"
                className="flex items-start gap-2.5 rounded-[10px] border border-border bg-warning-soft px-3.5 py-2.5 text-[13px] text-warning-text"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <div className="min-w-0">
                  <p className="font-semibold">{t("fallbackBannerTitle")}</p>
                  <p>{doc.fallback_reason}</p>
                </div>
              </div>
            ) : null}

            {/* Understandable Keyword Coverage Gauge + Chips + How Calculated Popover */}
            <section
              aria-label={t("howCalculatedTitle")}
              className="space-y-3 rounded-[12px] border border-border bg-surface-muted p-4"
              data-testid="ats-gauge"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant={doc.ats_gain > 0 ? "success" : "neutral"} className="tabular-nums">
                    {t("atsDeltaLabel", {
                      delta: doc.ats_gain > 0 ? `+${doc.ats_gain.toFixed(1)}` : doc.ats_gain.toFixed(1),
                    })}
                  </Badge>
                  {doc.cached ? (
                    <Badge variant="neutral">{t("cachedBadge")}</Badge>
                  ) : null}
                </div>
                <button
                  type="button"
                  onClick={() => setShowCalcPopover((v) => !v)}
                  aria-expanded={showCalcPopover}
                  data-testid="how-calculated-button"
                  className="inline-flex min-h-[32px] items-center gap-1.5 rounded-full border border-border bg-surface px-2.5 py-1 text-[12px] font-medium text-accent transition-colors hover:border-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  <HelpCircle className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span>{t("howCalculatedButton")}</span>
                </button>
              </div>

              {showCalcPopover ? (
                <div
                  role="region"
                  aria-label={t("howCalculatedTitle")}
                  data-testid="how-calculated-popover"
                  className="space-y-1 rounded-[10px] border border-border bg-surface p-3 text-[12px] text-text-muted"
                >
                  <p className="font-semibold text-text">{t("howCalculatedTitle")}</p>
                  <p>{t("howCalculatedRequired")}</p>
                  <p>{t("howCalculatedLiteral")}</p>
                  <p>{t("howCalculatedAlias")}</p>
                  <p>{t("howCalculatedDisclaimer")}</p>
                </div>
              ) : null}

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="space-y-1.5 rounded-[8px] border border-border bg-surface p-3">
                  <p className="text-[12px] font-medium uppercase tracking-wide text-text-muted">
                    {t("atsBeforeLabel")}
                  </p>
                  <p
                    className="text-[14px] font-semibold text-text tabular-nums"
                    data-testid="ats-before-value"
                  >
                    {t("coverageHeadline", {
                      matched: doc.matched_count_before ?? doc.matched_keywords_before.length,
                      total:
                        doc.total_keywords_count ??
                        doc.matched_keywords_before.length + doc.missing_keywords_before.length,
                    })}
                  </p>
                  <p className="text-[12px] text-text-muted tabular-nums">
                    {t("secondaryScoreLine", {
                      literalPct: doc.ats_before.toFixed(1),
                      aliasPct: (doc.ats_alias_before ?? doc.ats_before).toFixed(1),
                    })}
                  </p>
                </div>

                <div className="space-y-1.5 rounded-[8px] border border-border bg-surface p-3">
                  <p className="text-[12px] font-medium uppercase tracking-wide text-text-muted">
                    {t("atsAfterLabel")}
                  </p>
                  <p
                    className="text-[14px] font-semibold text-success-text tabular-nums"
                    data-testid="ats-after-value"
                  >
                    {t("coverageHeadline", {
                      matched: doc.matched_count_after ?? doc.matched_keywords_after.length,
                      total:
                        doc.total_keywords_count ??
                        doc.matched_keywords_after.length + doc.missing_keywords_after.length,
                    })}
                  </p>
                  <p className="text-[12px] text-text-muted tabular-nums">
                    {t("secondaryScoreLine", {
                      literalPct: doc.ats_after.toFixed(1),
                      aliasPct: (doc.ats_alias_after ?? doc.ats_after).toFixed(1),
                    })}
                  </p>
                </div>
              </div>

              {/* Matched & Newly Matched Keyword Chips */}
              {doc.matched_keywords_after.length > 0 ? (
                <div className="space-y-1.5" data-testid="matched-keywords-chips">
                  <p className="text-[12px] font-medium text-text-muted">
                    {t("matchedKeywordsLabel")}
                  </p>
                  <div className="flex flex-wrap gap-1.5">
                    {(doc.newly_matched_keywords ?? []).map((kw) => (
                      <Badge
                        key={`new-${kw}`}
                        variant="success"
                        data-testid={`newly-matched-chip-${kw}`}
                        className="ring-1 ring-success"
                      >
                        <PlusCircle className="h-3 w-3 shrink-0" aria-hidden="true" />
                        <span>+ {kw}</span>
                      </Badge>
                    ))}
                    {existingMatchedAfter.map((kw) => (
                      <Badge key={`mat-${kw}`} variant="success">
                        <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden="true" />
                        <span>{kw}</span>
                      </Badge>
                    ))}
                  </div>
                </div>
              ) : null}
            </section>

            {/* Missing Keywords ("Add only if you really have them" + weight tags) */}
            <section
              className="space-y-2 rounded-[12px] border border-border bg-surface p-4"
              data-testid="missing-keywords-panel"
            >
              <h3 className="text-[15px] font-semibold text-text">
                {t("missingHeading")}
              </h3>
              <p className="text-[12px] text-text-muted">{t("missingSubtext")}</p>
              {doc.missing_keywords_after.length === 0 ? (
                <p className="flex items-center gap-1.5 text-[13px] font-medium text-success-text">
                  <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{t("missingNoneLabel")}</span>
                </p>
              ) : (
                <div className="flex flex-wrap gap-1.5">
                  {doc.missing_required_after.map((kw) => (
                    <Badge key={`req-${kw}`} variant="warning">
                      <span>{kw}</span>
                      <span className="font-normal">({t("requiredWeightTag")})</span>
                    </Badge>
                  ))}
                  {doc.missing_preferred_after
                    .filter((kw) => !reqMissingSet.has(kw.toLowerCase()))
                    .map((kw) => (
                      <Badge key={`pref-${kw}`} variant="neutral">
                        <span>{kw}</span>
                        <span className="font-normal">({t("preferredWeightTag")})</span>
                      </Badge>
                    ))}
                </div>
              )}
            </section>

            {/* Action Toolbar (Copy + Download .md/.txt/.docx/.pdf) */}
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[40px]"
                onClick={() =>
                  void handleCopyText(doc.resume_markdown, t("copiedResumeToast"))
                }
              >
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("copyResumeButton")}</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[40px]"
                onClick={() =>
                  void handleCopyText(
                    doc.cover_letter_full_text,
                    t("copiedCoverLetterToast"),
                  )
                }
              >
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("copyCoverLetterButton")}</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[40px]"
                onClick={() => handleDownload("md")}
                data-testid="download-md-button"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("downloadMdButton")}</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[40px]"
                onClick={() => handleDownload("txt")}
                data-testid="download-txt-button"
              >
                <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("downloadTxtButton")}</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[40px]"
                disabled={exportingKey === "resume-docx"}
                onClick={() => void handleBinaryExport("docx", "resume")}
                data-testid="export-resume-docx-button"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("downloadResumeDocx")}</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[40px]"
                disabled={exportingKey === "resume-pdf"}
                onClick={() => void handleBinaryExport("pdf", "resume")}
                data-testid="export-resume-pdf-button"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("downloadResumePdf")}</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[40px]"
                disabled={exportingKey === "cover_letter-docx"}
                onClick={() => void handleBinaryExport("docx", "cover_letter")}
                data-testid="export-cover-docx-button"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("downloadCoverDocx")}</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[40px]"
                disabled={exportingKey === "cover_letter-pdf"}
                onClick={() => void handleBinaryExport("pdf", "cover_letter")}
                data-testid="export-cover-pdf-button"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("downloadCoverPdf")}</span>
              </Button>
            </div>

            {/* Structured ATS Resume Preview with Item & Block Traceability Chips */}
            <section className="space-y-4" data-testid="tailored-resume-section">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-[16px] font-semibold text-text">
                  {t("resumeTabHeading")}
                </h3>
                {locale !== "en" ? (
                  <Badge variant="neutral">{tCommon("generatedInEnglish")}</Badge>
                ) : null}
              </div>

              {sr ? (
                <div lang="en" className="space-y-4 rounded-[12px] border border-border bg-surface p-4">
                  {/* Contact Header + Block Traceability */}
                  <div className="space-y-2 border-b border-border pb-3">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <p className="text-[16px] font-semibold text-text">{sr.full_name}</p>
                        {sr.contact_line ? (
                          <p className="break-words text-[12px] text-text-muted">
                            {sr.contact_line}
                          </p>
                        ) : null}
                      </div>
                      <BlockTraceabilityChip
                        blockKey="block-Contact"
                        factIds={
                          (sr.contact_fact_ids?.length ?? 0) > 0
                            ? (sr.contact_fact_ids ?? ["contact:0"])
                            : ["contact:0"]
                        }
                        factMap={factMap}
                        expandedKey={expandedEvidenceKey}
                        onToggleExpand={toggleEvidence}
                      />
                    </div>
                  </div>

                  {/* Top Section: Relevant skills for this role */}
                  {sr.relevant_skills && (sr.relevant_skills.skills?.length ?? 0) > 0 ? (
                    <div className="space-y-2" data-testid="relevant-skills-section">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h4 className="text-[13px] font-semibold uppercase tracking-wide text-text-muted">
                          {t("relevantSkillsHeading")}
                        </h4>
                        <BlockTraceabilityChip
                          blockKey="block-RelevantSkills"
                          factIds={sr.relevant_skills.fact_ids ?? []}
                          factMap={factMap}
                          expandedKey={expandedEvidenceKey}
                          onToggleExpand={toggleEvidence}
                        />
                      </div>
                      <p className="rounded-[10px] border border-border bg-surface-muted p-3 text-[13px] font-medium text-text">
                        {(sr.relevant_skills.skills ?? []).join(", ")}
                      </p>
                    </div>
                  ) : null}

                  {/* Summary */}
                  {sr.summary_lines && sr.summary_lines.length > 0 ? (
                    <div className="space-y-2">
                      <h4 className="text-[13px] font-semibold uppercase tracking-wide text-text-muted">
                        {t("summaryHeading")}
                      </h4>
                      {sr.summary_lines.map((line, idx) => (
                        <CitedLineCard
                          key={`sum-${idx}`}
                          lineKey={`resume-Summary-${idx}`}
                          line={line}
                          factMap={factMap}
                          expandedKey={expandedEvidenceKey}
                          onToggleExpand={toggleEvidence}
                        />
                      ))}
                    </div>
                  ) : null}

                  {/* Grouped Skills + Block Traceability */}
                  {sr.skill_groups && sr.skill_groups.length > 0 ? (
                    <div className="space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h4 className="text-[13px] font-semibold uppercase tracking-wide text-text-muted">
                          {t("skillsHeading")}
                        </h4>
                        <BlockTraceabilityChip
                          blockKey="block-Skills"
                          factIds={Array.from(
                            new Set(sr.skill_groups.flatMap((g) => g.fact_ids ?? [])),
                          )}
                          factMap={factMap}
                          expandedKey={expandedEvidenceKey}
                          onToggleExpand={toggleEvidence}
                        />
                      </div>
                      <div className="space-y-1 rounded-[10px] border border-border bg-surface-muted p-3 text-[13px] text-text">
                        {sr.skill_groups.map((grp, idx) => (
                          <p key={`sg-${idx}`} className="break-words">
                            {sr.skill_groups &&
                            sr.skill_groups.length === 1 &&
                            grp.category_label === "Skills" ? (
                              <span>{grp.skills.join(", ")}</span>
                            ) : (
                              <>
                                <strong className="font-semibold">{grp.category_label}:</strong>{" "}
                                <span>{grp.skills.join(", ")}</span>
                              </>
                            )}
                          </p>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  {/* Experience */}
                  {sr.experience_entries && sr.experience_entries.length > 0 ? (
                    <div className="space-y-3">
                      <h4 className="text-[13px] font-semibold uppercase tracking-wide text-text-muted">
                        {t("experienceHeading")}
                      </h4>
                      {sr.experience_entries.map((exp, eIdx) => (
                        <div key={`exp-${exp.entry_key}`} className="space-y-1.5">
                          <p className="text-[14px] font-semibold text-text">{exp.title_line}</p>
                          {exp.tech_line ? (
                            <p className="text-[12px] italic text-text-muted">{exp.tech_line}</p>
                          ) : null}
                          {exp.role_skills_line ? (
                            <p className="text-[12px] italic text-text-muted">
                              {exp.role_skills_line}
                            </p>
                          ) : null}
                          <div className="space-y-2">
                            {(exp.bullets ?? []).map((b, bIdx) => (
                              <CitedLineCard
                                key={`exp-${eIdx}-${bIdx}`}
                                lineKey={`resume-Experience-${eIdx === 0 && bIdx === 0 ? "0" : `${eIdx}-${bIdx}`}`}
                                line={b}
                                factMap={factMap}
                                expandedKey={expandedEvidenceKey}
                                onToggleExpand={toggleEvidence}
                              />
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : null}

                  {/* Projects */}
                  {sr.project_entries && sr.project_entries.length > 0 ? (
                    <div className="space-y-3">
                      <h4 className="text-[13px] font-semibold uppercase tracking-wide text-text-muted">
                        {t("projectsHeading")}
                      </h4>
                      {sr.project_entries.map((proj, pIdx) => (
                        <div key={`proj-${proj.entry_key}`} className="space-y-1.5">
                          <p className="text-[14px] font-semibold text-text">{proj.title_line}</p>
                          {proj.tech_line ? (
                            <p className="text-[12px] italic text-text-muted">{proj.tech_line}</p>
                          ) : null}
                          {proj.role_skills_line ? (
                            <p className="text-[12px] italic text-text-muted">
                              {proj.role_skills_line}
                            </p>
                          ) : null}
                          <div className="space-y-2">
                            {(proj.bullets ?? []).map((b, bIdx) => (
                              <CitedLineCard
                                key={`proj-${pIdx}-${bIdx}`}
                                lineKey={`resume-Projects-${pIdx}-${bIdx}`}
                                line={b}
                                factMap={factMap}
                                expandedKey={expandedEvidenceKey}
                                onToggleExpand={toggleEvidence}
                              />
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : null}

                  {/* Education + Block Traceability */}
                  {sr.education_entries && sr.education_entries.length > 0 ? (
                    <div className="space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h4 className="text-[13px] font-semibold uppercase tracking-wide text-text-muted">
                          {t("educationHeading")}
                        </h4>
                        <BlockTraceabilityChip
                          blockKey="block-Education"
                          factIds={sr.education_entries.map((e) => e.fact_id)}
                          factMap={factMap}
                          expandedKey={expandedEvidenceKey}
                          onToggleExpand={toggleEvidence}
                        />
                      </div>
                      <div className="space-y-1 text-[13px] text-text">
                        {sr.education_entries.map((edu) => (
                          <p key={edu.fact_id}>{edu.text}</p>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  {/* Certifications + Block Traceability */}
                  {sr.certification_lines && sr.certification_lines.length > 0 ? (
                    <div className="space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h4 className="text-[13px] font-semibold uppercase tracking-wide text-text-muted">
                          {t("certificationsHeading")}
                        </h4>
                        <BlockTraceabilityChip
                          blockKey="block-Certifications"
                          factIds={sr.certification_lines.flatMap((c) => c.fact_ids)}
                          factMap={factMap}
                          expandedKey={expandedEvidenceKey}
                          onToggleExpand={toggleEvidence}
                        />
                      </div>
                      <ul className="list-disc space-y-1 pl-5 text-[13px] text-text">
                        {sr.certification_lines.map((c, idx) => (
                          <li key={`cert-${idx}`}>{c.text}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}

                  {/* Achievements + Block Traceability */}
                  {sr.achievement_lines && sr.achievement_lines.length > 0 ? (
                    <div className="space-y-2">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h4 className="text-[13px] font-semibold uppercase tracking-wide text-text-muted">
                          {t("achievementsHeading")}
                        </h4>
                        <BlockTraceabilityChip
                          blockKey="block-Achievements"
                          factIds={sr.achievement_lines.flatMap((a) => a.fact_ids)}
                          factMap={factMap}
                          expandedKey={expandedEvidenceKey}
                          onToggleExpand={toggleEvidence}
                        />
                      </div>
                      <ul className="list-disc space-y-1 pl-5 text-[13px] text-text">
                        {sr.achievement_lines.map((a, idx) => (
                          <li key={`ach-${idx}`}>{a.text}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                </div>
              ) : (
                <div lang="en" className="space-y-2">
                  {doc.resume_lines.map((line, idx) => (
                    <CitedLineCard
                      key={`fallback-${idx}`}
                      lineKey={`resume-${line.section}-${idx}`}
                      line={line}
                      factMap={factMap}
                      expandedKey={expandedEvidenceKey}
                      onToggleExpand={toggleEvidence}
                    />
                  ))}
                </div>
              )}
            </section>

            {/* Cover Letter (Templated Opening + Cited Body Paragraphs + Templated Closing) */}
            <section
              className="space-y-3 rounded-[12px] border border-border bg-surface p-4"
              data-testid="tailored-cover-letter-section"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-[16px] font-semibold text-text">
                  {t("coverLetterHeading")}
                </h3>
                {locale !== "en" ? (
                  <Badge variant="neutral">{tCommon("generatedInEnglish")}</Badge>
                ) : null}
              </div>
              <p lang="en" className="whitespace-pre-line break-words text-[13px] leading-[1.6] text-text">
                {doc.cover_letter_greeting}
              </p>
              <div lang="en" className="space-y-2">
                {doc.cover_letter_body_lines.map((line, idx) => (
                  <CitedLineCard
                    key={`cl-${idx}`}
                    lineKey={`cl-${idx}`}
                    line={line}
                    factMap={factMap}
                    expandedKey={expandedEvidenceKey}
                    onToggleExpand={toggleEvidence}
                  />
                ))}
              </div>
              <p lang="en" className="whitespace-pre-line break-words text-[13px] leading-[1.6] text-text">
                {doc.cover_letter_closing}
              </p>
            </section>

            {/* Blocked Ungrounded Lines Audit Panel */}
            {doc.blocked_lines.length > 0 ? (
              <section
                className="space-y-2.5 rounded-[12px] border border-border bg-warning-soft/50 p-4"
                data-testid="blocked-lines-panel"
              >
                <div className="flex items-center gap-2">
                  <ShieldAlert className="h-4 w-4 shrink-0 text-warning-text" aria-hidden="true" />
                  <h3 className="text-[15px] font-semibold text-text">
                    {t("blockedLinesHeading", { count: doc.blocked_lines.length })}
                  </h3>
                </div>
                <p className="text-[12px] text-text-muted">{t("blockedLinesSubtext")}</p>
                <div className="space-y-2">
                  {doc.blocked_lines.map((blk, idx) => (
                    <div
                      key={`blk-${idx}`}
                      className="space-y-1.5 rounded-[8px] border border-border bg-surface p-3 text-[12px]"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold text-text">{blk.section}</span>
                        <Badge
                          variant={
                            blk.resolution === "replaced_with_verbatim_fact" ? "neutral" : "warning"
                          }
                        >
                          {blk.resolution === "replaced_with_verbatim_fact"
                            ? t("resolutionReplacedBadge")
                            : t("resolutionDroppedBadge")}
                        </Badge>
                      </div>
                      <p lang="en" className="break-words text-text-muted line-through">
                        {blk.original_text}
                      </p>
                      <div className="flex flex-wrap gap-1.5">
                        {blk.reason_codes.map((code) => (
                          <Badge key={code} variant="danger">
                            {code}
                          </Badge>
                        ))}
                      </div>
                      <ul className="space-y-0.5 text-text-muted">
                        {blk.reason_messages.map((msg) => (
                          <li key={msg}>{msg}</li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
              </section>
            ) : null}
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}
