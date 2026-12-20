"use client";

import {
  AlertCircle,
  CheckCircle2,
  ExternalLink,
  FileText,
  Loader2,
  RefreshCw,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";

import { EmptyState } from "@/components/empty-state";
import { ResumeUploadDropzone } from "@/components/resume-upload-dropzone";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import {
  apiClient,
  extractApiError,
  uploadResumeFile,
  type ResumeDetail,
  type ResumePublic,
} from "@/lib/api-client";
import { resolveIntlLocale } from "@/lib/i18n/format";
import {
  formatExtractionSource,
  formatResumeError,
  isReadyResumeStatus,
} from "@/lib/resume-labels";

const RETRYABLE_ERROR_CODES = new Set([
  "RESUME_INTERRUPTED",
  "RESUME_EXTRACTION_TIMEOUT",
  "RESUME_OCR_TIMEOUT",
  "RESUME_EXTRACT_ERROR",
  "RESUME_PROFILE_PARSE_ERROR",
]);

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  return `${(kb / 1024).toFixed(2)} MB`;
}

function StatusBadge({ status, isActive }: { status: ResumePublic["status"]; isActive: boolean }) {
  const t = useTranslations("onboardingPage");
  if (isActive && isReadyResumeStatus(status)) {
    return (
      <Badge variant="success">
        {status === "confirmed" ? t("badgeActiveConfirmed") : t("badgeActiveParsed")}
      </Badge>
    );
  }
  switch (status) {
    case "parsed":
    case "confirmed":
      return <Badge variant="success">{t("badgeParsed")}</Badge>;
    case "needs_review":
      return <Badge variant="success">{t("statusReadyReview")}</Badge>;
    case "uploaded":
    case "parsing":
      return <Badge variant="accent">{t("badgeExtracting")}</Badge>;
    case "failed":
      return <Badge variant="danger">{t("badgeFailed")}</Badge>;
  }
}

export function OnboardingWorkspace({
  initialResumes,
  initialSelectedDetail,
  onSelectedChange,
}: {
  initialResumes: ResumePublic[];
  initialSelectedDetail: ResumeDetail | null;
  onSelectedChange?: (detail: ResumeDetail | null) => void;
}) {
  const router = useRouter();
  const t = useTranslations("onboardingPage");
  const tCommon = useTranslations("common");
  const locale = useLocale();
  const intlLocale = resolveIntlLocale(locale);
  const [resumes, setResumes] = useState<ResumePublic[]>(initialResumes);
  const [selected, setSelected] = useState<ResumeDetail | null>(initialSelectedDetail);

  useEffect(() => {
    onSelectedChange?.(selected);
  }, [selected, onSelectedChange]);
  const [uploading, setUploading] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [pollingTimedOutId, setPollingTimedOutId] = useState<string | null>(null);
  const [confirmDeleteTarget, setConfirmDeleteTarget] = useState<ResumePublic | null>(null);
  const [inactiveDuplicate, setInactiveDuplicate] = useState<{
    resumeId: string;
    versionNumber: number;
    message: string;
    canReactivate: boolean;
    canReparse: boolean;
  } | null>(null);

  const pollingTargetId =
    selected && (selected.status === "uploaded" || selected.status === "parsing")
      ? selected.id
      : resumes.find((r) => r.status === "uploaded" || r.status === "parsing")?.id ?? null;

  useEffect(() => {
    if (!pollingTargetId || pollingTimedOutId === pollingTargetId) return;
    let active = true;
    let timeoutId: ReturnType<typeof setTimeout> | null = null;
    const startedAt = Date.now();
    const MAX_POLL_MS = 90_000;
    let delayMs = 800;

    async function pollOnce() {
      if (!active || !pollingTargetId) return;
      if (Date.now() - startedAt >= MAX_POLL_MS) {
        setPollingTimedOutId(pollingTargetId);
        return;
      }

      try {
        const [detailRes, listRes] = await Promise.all([
          apiClient.GET("/api/v1/resumes/{resume_id}", {
            params: { path: { resume_id: pollingTargetId } },
          }),
          apiClient.GET("/api/v1/resumes"),
        ]);
        if (!active) return;
        if (listRes.data) setResumes(listRes.data);
        if (detailRes.data) {
          setSelected(detailRes.data);
          if (detailRes.data.status !== "uploaded" && detailRes.data.status !== "parsing") {
            setPollingTimedOutId(null);
            router.refresh();
            return;
          }
        }
      } catch {
        // Keep polling gently on transient network errors up to MAX_POLL_MS.
      }

      if (!active) return;
      if (Date.now() - startedAt >= MAX_POLL_MS) {
        setPollingTimedOutId(pollingTargetId);
        return;
      }
      delayMs = Math.min(2000, Math.round(delayMs * 1.4));
      timeoutId = setTimeout(pollOnce, delayMs);
    }

    timeoutId = setTimeout(pollOnce, delayMs);
    return () => {
      active = false;
      if (timeoutId !== null) clearTimeout(timeoutId);
    };
  }, [pollingTargetId, pollingTimedOutId, router]);

  async function refreshAll(preferredId?: string) {
    const listRes = await apiClient.GET("/api/v1/resumes");
    const nextList = listRes.data ?? [];
    setResumes(nextList);

    const target =
      (preferredId && nextList.find((r) => r.id === preferredId)) ||
      nextList.find((r) => r.is_active) ||
      nextList[0] ||
      null;
    if (!target) {
      setSelected(null);
      router.refresh();
      return;
    }
    const detailRes = await apiClient.GET("/api/v1/resumes/{resume_id}", {
      params: { path: { resume_id: target.id } },
    });
    if (detailRes.data) {
      setSelected(detailRes.data);
    }
    router.refresh();
  }

  async function handleSelectFile(file: File) {
    setUploading(true);
    setErrorBanner(null);
    setPollingTimedOutId(null);
    setInactiveDuplicate(null);
    const { data, error } = await uploadResumeFile(file);
    setUploading(false);

    if (error) {
      if (
        (error.code === "DUPLICATE_INACTIVE_RESUME" ||
          error.code === "DUPLICATE_FAILED_RESUME" ||
          error.code === "DUPLICATE_PROCESSING_RESUME") &&
        error.details &&
        typeof error.details === "object"
      ) {
        const details = error.details as {
          existing_resume_id?: string;
          version_number?: number;
          can_reactivate?: boolean;
          can_reparse?: boolean;
        };
        if (details.existing_resume_id) {
          setInactiveDuplicate({
            resumeId: details.existing_resume_id,
            versionNumber: details.version_number ?? 1,
            message: error.message,
            canReactivate: details.can_reactivate === true,
            canReparse: details.can_reparse === true,
          });
          return;
        }
      }
      setErrorBanner(error.message);
      return;
    }

    if (data) {
      setSelected({ ...data, extracted_text: null, extracted_links: [] });
      await refreshAll(data.id);
    }
  }

  async function handleViewVersion(resumeId: string) {
    setBusyId(resumeId);
    setErrorBanner(null);
    const { data, error, response } = await apiClient.GET("/api/v1/resumes/{resume_id}", {
      params: { path: { resume_id: resumeId } },
    });
    setBusyId(null);
    if (error) {
      setErrorBanner(extractApiError(error, response.status).message);
      return;
    }
    if (data) setSelected(data);
  }

  async function handleReactivate(resumeId: string) {
    setBusyId(resumeId);
    setErrorBanner(null);
    const { data, error, response } = await apiClient.POST("/api/v1/resumes/{resume_id}/reactivate", {
      params: { path: { resume_id: resumeId } },
    });
    setBusyId(null);
    if (error) {
      setErrorBanner(extractApiError(error, response.status).message);
      return;
    }
    setInactiveDuplicate(null);
    if (data) {
      await refreshAll(data.id);
    }
  }

  async function handleReparse(resumeId: string) {
    setBusyId(resumeId);
    setErrorBanner(null);
    setPollingTimedOutId(null);
    const { data, error, response } = await apiClient.POST("/api/v1/resumes/{resume_id}/reparse", {
      params: { path: { resume_id: resumeId } },
    });
    setBusyId(null);
    if (error) {
      setErrorBanner(extractApiError(error, response.status).message);
      return;
    }
    if (data) {
      setSelected({ ...data, extracted_text: null, extracted_links: [] });
      await refreshAll(data.id);
    }
  }

  async function handleDelete(resumeId: string) {
    setBusyId(resumeId);
    setErrorBanner(null);
    const { error, response } = await apiClient.DELETE("/api/v1/resumes/{resume_id}", {
      params: { path: { resume_id: resumeId } },
    });
    setBusyId(null);
    if (error) {
      setErrorBanner(extractApiError(error, response.status).message);
      return;
    }
    setInactiveDuplicate(null);
    await refreshAll();
  }

  return (
    <div className="space-y-6">
      <ResumeUploadDropzone uploading={uploading} onSelectFile={handleSelectFile} />

      {inactiveDuplicate ? (
        <div
          role="status"
          className="flex flex-col gap-3 rounded-[10px] border border-border bg-warning-soft px-4 py-3 text-warning-text sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="space-y-0.5 text-[14px]">
            <p className="font-medium">
              {t("duplicateTitle", { version: inactiveDuplicate.versionNumber })}
            </p>
            <p className="text-[12px]">{inactiveDuplicate.message}</p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            {inactiveDuplicate.canReactivate ? (
              <Button
                type="button"
                size="sm"
                className="min-h-[44px]"
                disabled={busyId === inactiveDuplicate.resumeId}
                onClick={() => handleReactivate(inactiveDuplicate.resumeId)}
              >
                <RotateCcw className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                <span>{t("reactivateBtn", { version: inactiveDuplicate.versionNumber })}</span>
              </Button>
            ) : null}
            {inactiveDuplicate.canReparse ? (
              <Button
                type="button"
                size="sm"
                className="min-h-[44px]"
                disabled={busyId === inactiveDuplicate.resumeId}
                onClick={() => {
                  const targetId = inactiveDuplicate.resumeId;
                  setInactiveDuplicate(null);
                  void handleReparse(targetId);
                }}
              >
                <RefreshCw className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                <span>{t("reparseBtn", { version: inactiveDuplicate.versionNumber })}</span>
              </Button>
            ) : null}
            <Button
              type="button"
              size="sm"
              variant="ghost"
              className="min-h-[44px]"
              onClick={() => setInactiveDuplicate(null)}
            >
              {tCommon("dismiss")}
            </Button>
          </div>
        </div>
      ) : null}

      {errorBanner ? (
        <div
          role="alert"
          className="rounded-[10px] border border-danger/30 bg-danger-soft px-4 py-3 text-[14px] text-danger-text"
        >
          {errorBanner}
        </div>
      ) : null}

      {selected ? (
        <Card>
          <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
            <div className="min-w-0 space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <CardTitle className="truncate text-[18px]">{selected.original_filename}</CardTitle>
                <Badge variant="neutral">v{selected.version_number}</Badge>
                <StatusBadge status={selected.status} isActive={selected.is_active} />
              </div>
              <CardDescription>
                {formatBytes(selected.size_bytes)}
                {formatExtractionSource(selected.extraction_method)
                  ? ` · ${formatExtractionSource(selected.extraction_method)}`
                  : ""}
                {selected.extracted_char_count != null
                  ? ` · ${t("charsUnit", { count: selected.extracted_char_count.toLocaleString(intlLocale) })}`
                  : ""}
              </CardDescription>
            </div>

            <div className="flex shrink-0 flex-wrap items-center gap-2">
              {!selected.is_active && isReadyResumeStatus(selected.status) ? (
                <Button
                  type="button"
                  size="sm"
                  className="min-h-[44px]"
                  disabled={busyId === selected.id}
                  onClick={() => handleReactivate(selected.id)}
                >
                  <RotateCcw className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                  <span>{t("setActiveBtn")}</span>
                </Button>
              ) : null}
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[44px]"
                disabled={
                  busyId === selected.id ||
                  selected.status === "uploaded" ||
                  selected.status === "parsing"
                }
                onClick={() => handleReparse(selected.id)}
              >
                <RefreshCw className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                <span>{t("reparseShortBtn")}</span>
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="min-h-[44px] text-danger-text hover:bg-danger-soft"
                disabled={
                  busyId === selected.id ||
                  selected.status === "uploaded" ||
                  selected.status === "parsing"
                }
                onClick={() => setConfirmDeleteTarget(selected)}
              >
                <Trash2 className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                <span>{tCommon("delete")}</span>
              </Button>
            </div>
          </CardHeader>

          <CardContent className="space-y-4">
            {selected.status === "uploaded" || selected.status === "parsing" ? (
              pollingTimedOutId === selected.id ? (
                <div
                  role="alert"
                  className="flex flex-col gap-3 rounded-[10px] border border-border bg-warning-soft px-4 py-4 text-[14px] text-warning-text sm:flex-row sm:items-center sm:justify-between"
                >
                  <div>
                    <p className="font-semibold">{t("takingLongerTitle")}</p>
                    <p className="text-[12px]">{t("takingLongerDesc")}</p>
                  </div>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="min-h-[44px] bg-surface text-text"
                    disabled={busyId === selected.id}
                    onClick={() => handleReparse(selected.id)}
                  >
                    {tCommon("retry")}
                  </Button>
                </div>
              ) : (
                <div
                  role="status"
                  className="flex items-center gap-3 rounded-[10px] border border-border bg-surface-muted px-4 py-4 text-[14px] text-text-muted"
                >
                  <Loader2 className="h-5 w-5 animate-spin text-accent" strokeWidth={1.75} aria-hidden="true" />
                  <span>{t("extractingMasking")}</span>
                </div>
              )
            ) : null}

            {selected.status === "failed" ? (() => {
              const friendly = formatResumeError(selected.error_code, selected.error_message);
              return (
                <div
                  role="alert"
                  className="flex flex-col gap-3 rounded-[10px] border border-danger/30 bg-danger-soft px-4 py-3 text-[14px] text-danger-text"
                >
                  <div className="flex items-start gap-2.5">
                    <AlertCircle className="mt-0.5 h-5 w-5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                    <div className="space-y-1">
                      <p className="font-semibold">{friendly.title}</p>
                      <p>{friendly.guidance}</p>
                      {selected.error_code ? (
                        <p className="text-[12px] text-text-muted">
                          {t("referenceCode", { code: selected.error_code })}
                        </p>
                      ) : null}
                    </div>
                  </div>
                  {selected.error_code && RETRYABLE_ERROR_CODES.has(selected.error_code) ? (
                    <div>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="min-h-[44px] bg-surface text-text"
                        disabled={busyId === selected.id}
                        onClick={() => handleReparse(selected.id)}
                      >
                        {t("retryExtractionBtn")}
                      </Button>
                    </div>
                  ) : null}
                </div>
              );
            })() : null}

            {isReadyResumeStatus(selected.status) && selected.extracted_text ? (() => {
              const safeLinks = (selected.extracted_links ?? []).filter(
                (item) => item.url.startsWith("https://") || item.url.startsWith("http://"),
              );
              return (
                <div className="space-y-4">
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[12px] text-text-muted">
                      <span className="inline-flex items-center gap-1.5 font-medium text-success-text">
                        <CheckCircle2 className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                        {t("extractedCleanBanner")}
                      </span>
                      <span>{t("reviewExtractedHint")}</span>
                    </div>
                    <pre
                      tabIndex={0}
                      aria-label={t("extractedPreviewAria")}
                      className="max-h-[420px] overflow-y-auto whitespace-pre-wrap rounded-[10px] border border-border bg-bg p-4 font-mono text-[12px] leading-[1.6] text-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                    >
                      {selected.extracted_text}
                    </pre>
                  </div>

                  {safeLinks.length > 0 ? (
                    <div className="space-y-2 rounded-[10px] border border-border bg-surface-muted p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-[14px] font-semibold text-text">
                          {t("extractedLinksTitle", { count: safeLinks.length })}
                        </p>
                        <p className="text-[12px] text-text-muted">{t("contactLinksOmitted")}</p>
                      </div>
                      <ul className="space-y-2">
                        {safeLinks.map((link) => (
                          <li
                            key={link.url}
                            className="flex flex-col gap-1 rounded-[8px] border border-border bg-bg px-3 py-2 sm:flex-row sm:items-center sm:justify-between"
                          >
                            <div className="min-w-0 space-y-0.5">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="text-[14px] font-medium text-text">
                                  {link.label || t("linkLabelFallback")}
                                </span>
                                <Badge variant="neutral">
                                  {link.is_contact ? t("contactLinkBadge") : t("projectLinkBadge")}
                                </Badge>
                              </div>
                              <a
                                href={link.url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex max-w-full items-center gap-1 break-all font-mono text-[12px] text-accent underline underline-offset-2"
                              >
                                <span>{link.url}</span>
                                <ExternalLink
                                  className="h-3.5 w-3.5 shrink-0"
                                  strokeWidth={1.75}
                                  aria-hidden="true"
                                />
                              </a>
                            </div>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                </div>
              );
            })() : null}
          </CardContent>
        </Card>
      ) : (
        <EmptyState
          title={t("noResumeTitle")}
          description={t("noResumeDesc")}
        />
      )}

      {resumes.length > 0 ? (
        <Card>
          <CardHeader>
            <CardTitle className="text-[18px]">
              {t("uploadedVersionsTitle", { count: resumes.length })}
            </CardTitle>
            <CardDescription>{t("uploadedVersionsDesc")}</CardDescription>
          </CardHeader>
          <CardContent className="divide-y divide-border p-0">
            {resumes.map((item) => {
              const isCurrent = selected?.id === item.id;
              return (
                <div
                  key={item.id}
                  className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between md:px-6"
                >
                  <div className="flex min-w-0 items-start gap-3">
                    <FileText
                      className="mt-0.5 h-5 w-5 shrink-0 text-text-muted"
                      strokeWidth={1.75}
                      aria-hidden="true"
                    />
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="truncate text-[14px] font-medium text-text">
                          {item.original_filename}
                        </span>
                        <Badge variant="neutral">v{item.version_number}</Badge>
                        <StatusBadge status={item.status} isActive={item.is_active} />
                      </div>
                      <p className="text-[12px] text-text-muted">
                        {t("uploadedDateMeta", {
                          size: formatBytes(item.size_bytes),
                          date: new Date(item.uploaded_at).toLocaleDateString(intlLocale, {
                            year: "numeric",
                            month: "short",
                            day: "numeric",
                          }),
                        })}
                        {item.error_code ? ` · ${formatResumeError(item.error_code, item.error_message).title}` : ""}
                      </p>
                    </div>
                  </div>

                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    <Button
                      type="button"
                      size="sm"
                      variant={isCurrent ? "ghost" : "outline"}
                      className="min-h-[44px]"
                      disabled={isCurrent || busyId === item.id}
                      onClick={() => handleViewVersion(item.id)}
                    >
                      {isCurrent ? t("viewingBtn") : t("inspectBtn")}
                    </Button>
                    {!item.is_active && isReadyResumeStatus(item.status) ? (
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="min-h-[44px]"
                        disabled={busyId === item.id}
                        onClick={() => handleReactivate(item.id)}
                      >
                        {t("makeActiveBtn")}
                      </Button>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </CardContent>
        </Card>
      ) : null}

      <Dialog
        open={Boolean(confirmDeleteTarget)}
        onOpenChange={(open) => {
          if (!open) setConfirmDeleteTarget(null);
        }}
      >
        <DialogContent>
          <DialogTitle>{t("deleteResumeTitle")}</DialogTitle>
          <DialogDescription>
            {confirmDeleteTarget
              ? `${t("deleteResumeConfirmDesc", {
                  filename: confirmDeleteTarget.original_filename,
                  version: confirmDeleteTarget.version_number,
                })} ${
                  confirmDeleteTarget.is_active
                    ? t("deleteResumeActiveNote")
                    : t("deleteResumeUndoNote")
                }`
              : ""}
          </DialogDescription>
          <div className="mt-5 flex flex-wrap justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              className="min-h-[44px]"
              onClick={() => setConfirmDeleteTarget(null)}
            >
              {tCommon("cancel")}
            </Button>
            <Button
              type="button"
              variant="danger"
              className="min-h-[44px]"
              disabled={!confirmDeleteTarget || busyId === confirmDeleteTarget.id}
              onClick={() => {
                if (!confirmDeleteTarget) return;
                const targetId = confirmDeleteTarget.id;
                setConfirmDeleteTarget(null);
                void handleDelete(targetId);
              }}
            >
              {t("deleteVersionBtn")}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
