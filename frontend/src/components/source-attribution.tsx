"use client";

import { useTranslations } from "next-intl";

import { getJobSourceAttribution } from "@/lib/job-format";

export interface SourceAttributionProps {
  job: {
    origin?: string | null;
    source_label?: string | null;
    source_attribution?: string | null;
  };
  parens?: boolean;
  prefix?: string;
  className?: string;
}

/** Render required Adzuna attribution link or non-official source label with zero noise on ATS/CSV cards. */
export function SourceAttribution({
  job,
  parens = false,
  prefix = "",
  className,
}: SourceAttributionProps) {
  const t = useTranslations("matches");
  const sourceMeta = getJobSourceAttribution(job);
  if (!sourceMeta) {
    return null;
  }

  const label =
    sourceMeta.label === "Added by you"
      ? t("addedByYou")
      : sourceMeta.label === "Jobs by Adzuna"
        ? t("adzunaSource")
        : sourceMeta.label;

  const content = sourceMeta.href ? (
    <a
      href={sourceMeta.href}
      target="_blank"
      rel="noopener noreferrer"
      lang="en"
      className="underline decoration-border underline-offset-2 hover:text-text"
    >
      {label}
    </a>
  ) : (
    label
  );

  return (
    <span className={className}>
      {prefix}
      {parens ? "(" : ""}
      {content}
      {parens ? ")" : ""}
    </span>
  );
}
