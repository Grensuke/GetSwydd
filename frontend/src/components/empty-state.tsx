import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export function EmptyState({
  title,
  description,
  action,
  className,
}: {
  title: string;
  description: string;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center rounded-[12px] border border-dashed border-border bg-surface px-6 py-12 text-center",
        className,
      )}
    >
      <svg
        width="120"
        height="88"
        viewBox="0 0 120 88"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        aria-hidden="true"
        className="mb-4"
      >
        <rect x="16" y="14" width="88" height="60" rx="10" className="fill-surface-muted stroke-border" strokeWidth="1.5" />
        <rect x="28" y="26" width="24" height="24" rx="6" className="fill-accent-soft stroke-accent" strokeWidth="1.5" />
        <path d="M35 38H45M40 33V43" className="stroke-accent" strokeWidth="1.5" strokeLinecap="round" />
        <path d="M60 32H92M60 42H84M28 60H76" className="stroke-text-muted" strokeWidth="1.5" strokeLinecap="round" />
      </svg>
      <h3 className="text-[18px] font-semibold tracking-[-0.01em] text-text">{title}</h3>
      <p className="mt-1.5 max-w-sm text-[14px] text-text-muted">{description}</p>
      {action ? <div className="mt-5">{action}</div> : null}
    </div>
  );
}
