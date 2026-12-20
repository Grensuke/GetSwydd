"use client";

import * as DialogPrimitive from "@radix-ui/react-dialog";
import { FileSearch, HelpCircle, Sparkles, X } from "lucide-react";
import { useEffect, useRef } from "react";
import { useTranslations } from "next-intl";

import type { ProfileSkillPublic } from "@/lib/api-client";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

export interface EvidenceTarget {
  skillName: string;
  evidence: string;
  evidenceStart: number | null;
  evidenceEnd: number | null;
  evidenceFound: boolean;
  source: ProfileSkillPublic["source"];
}

function HighlightedResumeBody({
  extractedText,
  target,
  unavailableLabel,
}: {
  extractedText: string | null | undefined;
  target: EvidenceTarget | null;
  unavailableLabel: string;
}) {
  const markRef = useRef<HTMLElement | null>(null);

  const hasValidSpan =
    Boolean(extractedText) &&
    target !== null &&
    target.evidenceFound &&
    target.evidenceStart !== null &&
    target.evidenceEnd !== null &&
    target.evidenceStart >= 0 &&
    target.evidenceEnd > target.evidenceStart &&
    target.evidenceEnd <= (extractedText?.length ?? 0);

  useEffect(() => {
    if (!hasValidSpan || !markRef.current) return;
    const reduced =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    markRef.current.scrollIntoView({
      behavior: reduced ? "auto" : "smooth",
      block: "center",
    });
  }, [hasValidSpan, target?.evidenceStart, target?.evidenceEnd, target?.skillName]);

  if (!extractedText) {
    return (
      <div className="rounded-[8px] border border-border bg-surface-muted p-4 text-[14px] text-text-muted">
        {unavailableLabel}
      </div>
    );
  }

  if (!hasValidSpan || target === null || target.evidenceStart === null || target.evidenceEnd === null) {
    return (
      <pre className="whitespace-pre-wrap break-words font-mono text-[12px] leading-[1.6] text-text-muted">
        {extractedText}
      </pre>
    );
  }

  const start = target.evidenceStart;
  const end = target.evidenceEnd;

  return (
    <pre className="whitespace-pre-wrap break-words font-mono text-[12px] leading-[1.6] text-text-muted">
      {extractedText.slice(0, start)}
      <mark
        ref={markRef}
        data-testid="evidence-highlight-mark"
        className="rounded-[4px] bg-accent-soft px-1 py-0.5 font-semibold text-accent ring-2 ring-accent/35"
      >
        {extractedText.slice(start, end)}
      </mark>
      {extractedText.slice(end)}
    </pre>
  );
}

export function EvidencePane({
  extractedText,
  target,
  resumeFilename,
  className,
}: {
  extractedText: string | null | undefined;
  target: EvidenceTarget | null;
  resumeFilename?: string | null;
  className?: string;
}) {
  const t = useTranslations("profile");
  return (
    <section
      aria-label={t("evidenceHeading")}
      className={cn(
        "rounded-[12px] border border-border bg-surface p-5 shadow-[var(--shadow-card)]",
        className,
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-border pb-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <FileSearch className="h-4 w-4 shrink-0 text-accent" strokeWidth={1.75} />
            <h2 className="text-[16px] font-semibold text-text">{t("evidenceHeading")}</h2>
          </div>
          <p className="mt-0.5 truncate text-[12px] text-text-muted">
            {resumeFilename
              ? t("evidenceSourceFile", { filename: resumeFilename })
              : t("evidenceSelectHint")}
          </p>
        </div>
        {target ? (
          <Badge variant={target.source === "inferred" ? "warning" : "accent"}>
            {target.source === "inferred" ? (
              <span className="inline-flex items-center gap-1">
                <Sparkles className="h-3 w-3" strokeWidth={1.75} />
                {target.skillName}
              </span>
            ) : (
              target.skillName
            )}
          </Badge>
        ) : null}
      </div>

      {target ? (
        <div className="mt-3 rounded-[8px] border border-border bg-surface-muted px-3 py-2.5 text-[12px]">
          {target.evidenceFound ? (
            <p className="text-text">
              <span className="font-medium text-accent">{t("matchedSnippetLabel")}</span>{" "}
              <span className="text-text-muted">&ldquo;{target.evidence}&rdquo;</span>
            </p>
          ) : (
            <p className="flex items-center gap-1.5 text-warning-text" data-testid="evidence-not-found">
              <HelpCircle className="h-3.5 w-3.5 shrink-0 text-warning" strokeWidth={1.75} />
              <span>
                {t("snippetNotFound", { detail: target.evidence || t("customBadge") })}
              </span>
            </p>
          )}
        </div>
      ) : (
        <div className="mt-3 rounded-[8px] border border-border bg-surface-muted px-3 py-2 text-[12px] text-text-muted">
          {t("hoverInspectHint")}
        </div>
      )}

      <div className="mt-3 max-h-[540px] overflow-y-auto rounded-[8px] border border-border bg-bg p-3.5">
        <HighlightedResumeBody
          extractedText={extractedText}
          target={target}
          unavailableLabel={t("evidenceUnavailable")}
        />
      </div>
    </section>
  );
}

export function MobileEvidenceSheet({
  open,
  onOpenChange,
  extractedText,
  target,
  resumeFilename,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  extractedText: string | null | undefined;
  target: EvidenceTarget | null;
  resumeFilename?: string | null;
}) {
  const t = useTranslations("profile");
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/45 backdrop-blur-[1px] lg:hidden" />
        <DialogPrimitive.Content
          aria-label={t("mobileDrawerTitle")}
          className="fixed inset-x-0 bottom-0 z-50 max-h-[82vh] overflow-y-auto rounded-t-[16px] border-t border-border bg-surface p-5 text-text shadow-[var(--shadow-float)] lg:hidden"
        >
          <div className="flex items-center justify-between gap-3 border-b border-border pb-3">
            <div>
              <DialogPrimitive.Title className="text-[16px] font-semibold text-text">
                {t("mobileDrawerTitle")} {target ? `· ${target.skillName}` : ""}
              </DialogPrimitive.Title>
              <DialogPrimitive.Description className="text-[12px] text-text-muted">
                {resumeFilename || t("mobileDrawerFallbackFile")}
              </DialogPrimitive.Description>
            </div>
            <DialogPrimitive.Close
              aria-label={t("closeEvidenceAria")}
              className="inline-flex h-11 w-11 items-center justify-center rounded-[8px] text-text-muted hover:bg-surface-muted hover:text-text cursor-pointer"
            >
              <X className="h-4 w-4" strokeWidth={1.75} />
            </DialogPrimitive.Close>
          </div>
          <div className="mt-4">
            {target && !target.evidenceFound ? (
              <p
                data-testid="mobile-evidence-not-found"
                className="mb-3 flex items-center gap-1.5 rounded-[8px] border border-warning/30 bg-warning-soft px-3 py-2 text-[12px] text-warning-text"
              >
                <HelpCircle className="h-3.5 w-3.5 shrink-0 text-warning" strokeWidth={1.75} />
                <span>{t("snippetNotFound", { detail: target.evidence || t("customBadge") })}</span>
              </p>
            ) : null}
            <div className="max-h-[55vh] overflow-y-auto rounded-[8px] border border-border bg-bg p-3.5">
              <HighlightedResumeBody
                extractedText={extractedText}
                target={target}
                unavailableLabel={t("evidenceUnavailable")}
              />
            </div>
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
