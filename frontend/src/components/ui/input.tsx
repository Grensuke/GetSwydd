import type { InputHTMLAttributes } from "react";

import { cn } from "@/lib/utils";

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  hasError?: boolean;
}

export function Input({ className, hasError = false, ...props }: InputProps) {
  return (
    <input
      aria-invalid={hasError || undefined}
      className={cn(
        "flex h-11 w-full rounded-[8px] border bg-surface px-3.5 text-[14px] text-text placeholder:text-text-muted transition-colors duration-150 disabled:cursor-not-allowed disabled:bg-surface-muted disabled:opacity-60",
        hasError
          ? "border-danger focus-visible:outline-danger"
          : "border-border hover:border-text-muted/50 focus-visible:border-accent",
        className,
      )}
      {...props}
    />
  );
}
