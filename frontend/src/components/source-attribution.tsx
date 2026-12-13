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
  const sourceMeta = getJobSourceAttribution(job);
  if (!sourceMeta) {
    return null;
  }

  const content = sourceMeta.href ? (
    <a
      href={sourceMeta.href}
      target="_blank"
      rel="noopener noreferrer"
      className="underline decoration-border underline-offset-2 hover:text-text"
    >
      {sourceMeta.label}
    </a>
  ) : (
    sourceMeta.label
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
