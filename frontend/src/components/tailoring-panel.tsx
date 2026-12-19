"use client";

import {
  AlertCircle,
  CheckCircle2,
  Copy,
  Download,
  FileCheck2,
  FileText,
  Loader2,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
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
import { TAILORING_STRINGS } from "@/lib/i18n/tailoring-strings";
import { cn } from "@/lib/utils";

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
  const isOpen = expandedKey === lineKey;
  const linkedFacts = line.fact_ids
    .map((fid) => factMap.get(fid))
    .filter((f): f is TailoringFactPublic => Boolean(f));
  const origin = line.line_origin ?? (line.fallback_verbatim ? "verbatim" : "rewritten");

  return (
    <div className="space-y-2 rounded-[10px] border border-border bg-surface-muted p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="min-w-0 flex-1 break-words text-[13px] leading-[1.55] text-text">
          {line.text}
        </p>
        <div className="flex flex-wrap items-center gap-1.5">
          {origin === "rewritten" ? (
            <Badge variant="accent">{TAILORING_STRINGS.rewrittenBadge}</Badge>
          ) : (
            <Badge variant="neutral">{TAILORING_STRINGS.verbatimBadge}</Badge>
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
                ? TAILORING_STRINGS.evidenceHideLabel
                : TAILORING_STRINGS.evidenceChipCount(line.fact_ids.length)}
            </span>
          </button>
        </div>
      </div>

      {isOpen ? (
        <div
          data-testid={`evidence-drawer-${lineKey}`}
          className="space-y-2 rounded-[8px] border border-border bg-surface p-2.5 text-[12px]"
        >
          {linkedFacts.map((fact) => (
            <div
              key={fact.fact_id}
              className="space-y-1 border-b border-border/60 pb-1.5 last:border-0 last:pb-0"
            >
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="font-mono text-[12px] font-semibold text-accent">
                  {fact.fact_id}
                </span>
                <span className="font-medium text-text">{fact.title}</span>
              </div>
              <p className="text-text-muted">
                <strong className="text-text">{TAILORING_STRINGS.confirmedFactLabel}</strong>{" "}
                {fact.text}
              </p>
              <p className="text-text-muted">
                <strong className="text-text">{TAILORING_STRINGS.resumeSnippetLabel}</strong>{" "}
                {fact.evidence}
              </p>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}

export function TailoringPanel({ jobId }: TailoringPanelProps) {
  const [loading, setLoading] = useState(true);
  const [doc, setDoc] = useState<TailoredDocumentPublic | null>(null);
  const [dailyUsed, setDailyUsed] = useState(0);
  const [dailyLimit, setDailyLimit] = useState(10);
  const [generating, setGenerating] = useState(false);
  const [exportingKey, setExportingKey] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [errorCode, setErrorCode] = useState<string | null>(null);
  const [expandedEvidenceKey, setExpandedEvidenceKey] = useState<string | null>(null);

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
      setErrorMsg(parsed.message);
      setErrorCode(parsed.code);
      toast.error(parsed.message);
      return;
    }

    setDoc(data);
    if (!data.cached) {
      setDailyUsed((u) => Math.min(dailyLimit, u + 1));
    }
    toast.success(TAILORING_STRINGS.generatedToast);
  }

  async function handleCopyText(value: string, successToast: string) {
    try {
      await navigator.clipboard.writeText(value);
      toast.success(successToast);
    } catch {
      toast.error(TAILORING_STRINGS.clipboardErrorToast);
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
    toast.success(TAILORING_STRINGS.downloadedToast(`.${ext}`));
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
        toast.error(TAILORING_STRINGS.exportFailedToast);
        return;
      }
      const blob = await res.blob();
      const cd = res.headers.get("content-disposition") ?? "";
      const match = cd.match(/filename="([^"]+)"/i);
      const fallbackSlug = docKind === "resume" ? "resume" : "cover-letter";
      const filename = match?.[1] || `getswydd-${fallbackSlug}-${doc.job_id.slice(0, 8)}.${fmt}`;
      downloadBlob(filename, blob);
      toast.success(TAILORING_STRINGS.downloadedToast(`.${fmt}`));
    } catch {
      toast.error(TAILORING_STRINGS.exportFailedToast);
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

  return (
    <Card data-testid="tailoring-panel">
      <CardHeader className="space-y-2">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 flex-1 space-y-1">
            <CardTitle className="flex items-center gap-2 text-[18px]">
              <Sparkles className="h-4 w-4 shrink-0 text-accent" aria-hidden="true" />
              <span>{TAILORING_STRINGS.sectionTitle}</span>
            </CardTitle>
            <CardDescription className="text-[13px] leading-[1.5]">
              {TAILORING_STRINGS.sectionSubtitle}
            </CardDescription>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="neutral" className="tabular-nums">
              {TAILORING_STRINGS.quotaStatus(dailyUsed, dailyLimit)}
            </Badge>
            <Button
              type="button"
              onClick={() => void handleTailor(Boolean(doc))}
              disabled={generating || loading}
              className="min-h-[44px]"
              data-testid="tailor-generate-button"
            >
              {generating ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  <span>{TAILORING_STRINGS.generatingButton}</span>
                </>
              ) : (
                <span>
                  {doc ? TAILORING_STRINGS.regenerateButton : TAILORING_STRINGS.tailorButton}
                </span>
              )}
            </Button>
          </div>
        </div>
      </CardHeader>

      <CardContent className="space-y-5">
        {loading ? (
          <div className="space-y-2" aria-label={TAILORING_STRINGS.loadingLabel}>
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-24 w-full" />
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
                <Link href="/profile">{TAILORING_STRINGS.goToProfileLabel}</Link>
              </Button>
            ) : null}
          </div>
        ) : null}

        {!loading && !doc && !errorMsg ? (
          <p className="rounded-[10px] border border-border bg-surface-muted px-3.5 py-3 text-[13px] leading-[1.55] text-text-muted">
            {TAILORING_STRINGS.readyEmptyPrompt}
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
                  <p className="font-semibold">{TAILORING_STRINGS.noImprovementTitle}</p>
                  <p>{doc.status_message || TAILORING_STRINGS.noImprovementFallback}</p>
                </div>
              </div>
            ) : null}

            {doc.used_fallback && doc.fallback_reason ? (
              <div
                role="status"
                className="flex items-start gap-2.5 rounded-[10px] border border-border bg-warning-soft px-3.5 py-2.5 text-[13px] text-warning-text"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <div className="min-w-0">
                  <p className="font-semibold">{TAILORING_STRINGS.fallbackBannerTitle}</p>
                  <p>{doc.fallback_reason}</p>
                </div>
              </div>
            ) : null}

            {/* Before / After ATS Keyword Proxy Gauge */}
            <section
              aria-label="ATS keyword match proxy"
              className="space-y-3 rounded-[12px] border border-border bg-surface-muted p-4"
              data-testid="ats-gauge"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant={doc.ats_gain > 0 ? "success" : "neutral"} className="tabular-nums">
                    {TAILORING_STRINGS.atsDeltaLabel(doc.ats_gain)}
                  </Badge>
                  {doc.cached ? (
                    <Badge variant="neutral">{TAILORING_STRINGS.cachedBadge}</Badge>
                  ) : null}
                </div>
                <span className="font-mono text-[12px] text-text-muted">
                  {doc.provider}/{doc.model}
                </span>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="space-y-1.5 rounded-[8px] border border-border bg-surface p-3">
                  <div className="flex items-center justify-between gap-2 text-[13px]">
                    <span className="font-medium text-text-muted">
                      {TAILORING_STRINGS.atsBeforeLabel}
                    </span>
                    <span
                      className="font-mono text-[16px] font-semibold text-text tabular-nums"
                      data-testid="ats-before-value"
                    >
                      {TAILORING_STRINGS.atsPercentValue(doc.ats_before)}
                    </span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-surface-muted">
                    <div
                      className="h-full rounded-full bg-text-muted/60 transition-all"
                      style={{ width: `${Math.min(100, Math.max(0, doc.ats_before))}%` }}
                    />
                  </div>
                </div>

                <div className="space-y-1.5 rounded-[8px] border border-border bg-surface p-3">
                  <div className="flex items-center justify-between gap-2 text-[13px]">
                    <span className="font-medium text-text">
                      {TAILORING_STRINGS.atsAfterLabel}
                    </span>
                    <span
                      className="font-mono text-[16px] font-semibold text-success-text tabular-nums"
                      data-testid="ats-after-value"
                    >
                      {TAILORING_STRINGS.atsPercentValue(doc.ats_after)}
                    </span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-surface-muted">
                    <div
                      className={cn(
                        "h-full rounded-full transition-all",
                        doc.ats_after >= doc.ats_before ? "bg-success" : "bg-accent",
                      )}
                      style={{ width: `${Math.min(100, Math.max(0, doc.ats_after))}%` }}
                    />
                  </div>
                </div>
              </div>

              <p className="text-[12px] text-text-muted">{TAILORING_STRINGS.atsDisclaimer}</p>
            </section>

            {/* Missing Keywords ("add only if you really have them") */}
            <section
              className="space-y-2 rounded-[12px] border border-border bg-surface p-4"
              data-testid="missing-keywords-panel"
            >
              <h3 className="text-[15px] font-semibold text-text">
                {TAILORING_STRINGS.missingHeading}
              </h3>
              <p className="text-[12px] text-text-muted">{TAILORING_STRINGS.missingSubtext}</p>
              {doc.missing_keywords_after.length === 0 ? (
                <p className="flex items-center gap-1.5 text-[13px] font-medium text-success-text">
                  <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>{TAILORING_STRINGS.missingNoneLabel}</span>
                </p>
              ) : (
                <div className="flex flex-wrap gap-1.5">
                  {doc.missing_required_after.map((kw) => (
                    <Badge key={`req-${kw}`} variant="warning">
                      <span>{TAILORING_STRINGS.missingRequiredPrefix}</span>
                      <span>{kw}</span>
                    </Badge>
                  ))}
                  {doc.missing_preferred_after.map((kw) => (
                    <Badge key={`pref-${kw}`} variant="neutral">
                      <span>{TAILORING_STRINGS.missingPreferredPrefix}</span>
                      <span>{kw}</span>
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
                className="min-h-[38px]"
                onClick={() =>
                  void handleCopyText(doc.resume_markdown, TAILORING_STRINGS.copiedResumeToast)
                }
              >
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{TAILORING_STRINGS.copyResumeButton}</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[38px]"
                onClick={() =>
                  void handleCopyText(
                    doc.cover_letter_full_text,
                    TAILORING_STRINGS.copiedCoverLetterToast,
                  )
                }
              >
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{TAILORING_STRINGS.copyCoverLetterButton}</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[38px]"
                onClick={() => handleDownload("md")}
                data-testid="download-md-button"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{TAILORING_STRINGS.downloadMdButton}</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[38px]"
                onClick={() => handleDownload("txt")}
                data-testid="download-txt-button"
              >
                <FileText className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{TAILORING_STRINGS.downloadTxtButton}</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[38px]"
                disabled={exportingKey === "resume-docx"}
                onClick={() => void handleBinaryExport("docx", "resume")}
                data-testid="export-resume-docx-button"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{TAILORING_STRINGS.downloadResumeDocx}</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[38px]"
                disabled={exportingKey === "resume-pdf"}
                onClick={() => void handleBinaryExport("pdf", "resume")}
                data-testid="export-resume-pdf-button"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{TAILORING_STRINGS.downloadResumePdf}</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[38px]"
                disabled={exportingKey === "cover_letter-docx"}
                onClick={() => void handleBinaryExport("docx", "cover_letter")}
                data-testid="export-cover-docx-button"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{TAILORING_STRINGS.downloadCoverDocx}</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[38px]"
                disabled={exportingKey === "cover_letter-pdf"}
                onClick={() => void handleBinaryExport("pdf", "cover_letter")}
                data-testid="export-cover-pdf-button"
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{TAILORING_STRINGS.downloadCoverPdf}</span>
              </Button>
            </div>

            {/* Structured ATS Resume Preview with Evidence Chips */}
            <section className="space-y-4" data-testid="tailored-resume-section">
              <h3 className="text-[16px] font-semibold text-text">
                {TAILORING_STRINGS.resumeTabHeading}
              </h3>

              {sr ? (
                <div className="space-y-4 rounded-[12px] border border-border bg-surface p-4">
                  <div className="border-b border-border pb-2.5">
                    <p className="text-[16px] font-semibold text-text">{sr.full_name}</p>
                    {sr.contact_line ? (
                      <p className="break-words text-[12px] text-text-muted">{sr.contact_line}</p>
                    ) : null}
                  </div>

                  {sr.summary_lines && sr.summary_lines.length > 0 ? (
                    <div className="space-y-2">
                      <h4 className="text-[13px] font-semibold uppercase tracking-wide text-text-muted">
                        {TAILORING_STRINGS.summaryHeading}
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

                  {sr.skill_groups && sr.skill_groups.length > 0 ? (
                    <div className="space-y-1.5">
                      <h4 className="text-[13px] font-semibold uppercase tracking-wide text-text-muted">
                        {TAILORING_STRINGS.skillsHeading}
                      </h4>
                      <div className="space-y-1 rounded-[10px] border border-border bg-surface-muted p-3 text-[13px] text-text">
                        {sr.skill_groups.map((grp, idx) => (
                          <p key={`sg-${idx}`} className="break-words">
                            {sr.skill_groups && sr.skill_groups.length === 1 && grp.category_label === "Skills" ? (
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

                  {sr.experience_entries && sr.experience_entries.length > 0 ? (
                    <div className="space-y-3">
                      <h4 className="text-[13px] font-semibold uppercase tracking-wide text-text-muted">
                        {TAILORING_STRINGS.experienceHeading}
                      </h4>
                      {sr.experience_entries.map((exp, eIdx) => (
                        <div key={`exp-${exp.entry_key}`} className="space-y-1.5">
                          <p className="text-[14px] font-semibold text-text">{exp.title_line}</p>
                          {exp.tech_line ? (
                            <p className="text-[12px] italic text-text-muted">{exp.tech_line}</p>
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

                  {sr.project_entries && sr.project_entries.length > 0 ? (
                    <div className="space-y-3">
                      <h4 className="text-[13px] font-semibold uppercase tracking-wide text-text-muted">
                        {TAILORING_STRINGS.projectsHeading}
                      </h4>
                      {sr.project_entries.map((proj, pIdx) => (
                        <div key={`proj-${proj.entry_key}`} className="space-y-1.5">
                          <p className="text-[14px] font-semibold text-text">{proj.title_line}</p>
                          {proj.tech_line ? (
                            <p className="text-[12px] italic text-text-muted">{proj.tech_line}</p>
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

                  {sr.education_entries && sr.education_entries.length > 0 ? (
                    <div className="space-y-1.5">
                      <h4 className="text-[13px] font-semibold uppercase tracking-wide text-text-muted">
                        {TAILORING_STRINGS.educationHeading}
                      </h4>
                      <div className="space-y-1 text-[13px] text-text">
                        {sr.education_entries.map((edu) => (
                          <p key={edu.fact_id}>{edu.text}</p>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  {sr.certification_lines && sr.certification_lines.length > 0 ? (
                    <div className="space-y-1.5">
                      <h4 className="text-[13px] font-semibold uppercase tracking-wide text-text-muted">
                        {TAILORING_STRINGS.certificationsHeading}
                      </h4>
                      <ul className="list-disc space-y-1 pl-5 text-[13px] text-text">
                        {sr.certification_lines.map((c, idx) => (
                          <li key={`cert-${idx}`}>{c.text}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}

                  {sr.achievement_lines && sr.achievement_lines.length > 0 ? (
                    <div className="space-y-1.5">
                      <h4 className="text-[13px] font-semibold uppercase tracking-wide text-text-muted">
                        {TAILORING_STRINGS.achievementsHeading}
                      </h4>
                      <ul className="list-disc space-y-1 pl-5 text-[13px] text-text">
                        {sr.achievement_lines.map((a, idx) => (
                          <li key={`ach-${idx}`}>{a.text}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                </div>
              ) : (
                <div className="space-y-2">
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
              <h3 className="text-[16px] font-semibold text-text">
                {TAILORING_STRINGS.coverLetterHeading}
              </h3>
              <p className="whitespace-pre-line break-words text-[13px] leading-[1.6] text-text">
                {doc.cover_letter_greeting}
              </p>
              <div className="space-y-2">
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
              <p className="whitespace-pre-line break-words text-[13px] leading-[1.6] text-text">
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
                    {TAILORING_STRINGS.blockedLinesHeading(doc.blocked_lines.length)}
                  </h3>
                </div>
                <p className="text-[12px] text-text-muted">{TAILORING_STRINGS.blockedLinesSubtext}</p>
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
                            ? TAILORING_STRINGS.resolutionReplacedBadge
                            : TAILORING_STRINGS.resolutionDroppedBadge}
                        </Badge>
                      </div>
                      <p className="break-words text-text-muted line-through">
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
