"use client";

import { Check, Plus, Sparkles, X } from "lucide-react";
import { useTranslations } from "next-intl";

import { cn } from "@/lib/utils";

export type SkillChipVariant = "matched" | "missing" | "inferred" | "editable";

export interface SkillChipProps {
  name: string;
  variant?: SkillChipVariant;
  active?: boolean;
  onRemove?: () => void;
  onFocusEvidence?: () => void;
  className?: string;
}

export function SkillChip({
  name,
  variant = "matched",
  active = false,
  onRemove,
  onFocusEvidence,
  className,
}: SkillChipProps) {
  const t = useTranslations("profile");
  const baseClass =
    "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[12px] font-medium transition-colors duration-150";

  const variantClass = {
    matched: "border-accent/20 bg-accent-soft text-accent",
    missing: "border-border bg-surface-muted text-text-muted",
    inferred: "border-dashed border-border bg-surface text-text",
    editable: "border-border bg-surface text-text hover:border-accent/50",
  }[variant];

  return (
    <span
      onMouseEnter={onFocusEvidence}
      onFocus={onFocusEvidence}
      tabIndex={onFocusEvidence ? 0 : undefined}
      className={cn(
        baseClass,
        variantClass,
        active && "border-accent bg-accent-soft text-accent ring-2 ring-accent/20",
        onFocusEvidence && "cursor-pointer",
        className,
      )}
    >
      {variant === "matched" ? (
        <Check className="h-3 w-3 shrink-0" strokeWidth={2} aria-hidden="true" />
      ) : null}
      {variant === "missing" ? (
        <Plus className="h-3 w-3 shrink-0" strokeWidth={2} aria-hidden="true" />
      ) : null}
      <span>{name}</span>
      {variant === "inferred" ? (
        <span className="inline-flex items-center gap-1 rounded-full bg-warning-soft px-1.5 py-0.5 text-[10px] font-medium text-warning-text">
          <Sparkles className="h-2.5 w-2.5 text-warning" strokeWidth={1.75} aria-hidden="true" />
          {t("inferredBadge")}
        </span>
      ) : null}
      {onRemove ? (
        <button
          type="button"
          onClick={onRemove}
          aria-label={t("removeSkillAria", { name })}
          className="ml-0.5 inline-flex h-4 w-4 items-center justify-center rounded-full text-text-muted hover:bg-surface-muted hover:text-text cursor-pointer"
        >
          <X className="h-3 w-3" strokeWidth={1.75} />
        </button>
      ) : null}
    </span>
  );
}
