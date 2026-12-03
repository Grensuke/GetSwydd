import type { TextareaHTMLAttributes } from "react";

import { cn } from "@/lib/utils";

export interface TextareaProps extends TextareaHTMLAttributes<HTMLTextAreaElement> {
  hasError?: boolean;
}

export function Textarea({ className, hasError = false, ...props }: TextareaProps) {
  return (
    <textarea
      aria-invalid={hasError || undefined}
      className={cn(
        "flex min-h-[88px] w-full rounded-[8px] border bg-surface px-3.5 py-2.5 text-[14px] text-text placeholder:text-text-muted transition-colors duration-150 disabled:cursor-not-allowed disabled:bg-surface-muted disabled:opacity-60",
        hasError
          ? "border-danger focus-visible:outline-danger"
          : "border-border hover:border-text-muted/50 focus-visible:border-accent",
        className,
      )}
      {...props}
    />
  );
}
