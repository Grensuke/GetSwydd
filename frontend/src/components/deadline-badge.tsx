"use client";

import { AlertCircle, Clock, HelpCircle } from "lucide-react";
import { useTranslations } from "next-intl";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

export type DeadlineUrgency = "urgent" | "soon" | "normal" | "unconfirmed";

export interface DeadlineBadgeProps {
  daysRemaining?: number | null;
  confidence?: "high" | "medium" | "low" | "none";
  formattedDate?: string;
  className?: string;
}

export function DeadlineBadge({
  daysRemaining,
  confidence = "high",
  formattedDate,
  className,
}: DeadlineBadgeProps) {
  const t = useTranslations("matches");

  if (daysRemaining === null || daysRemaining === undefined || confidence === "low" || confidence === "none") {
    return (
      <Badge variant="neutral" className={cn("tabular-mono", className)}>
        <HelpCircle className="h-3.5 w-3.5 text-text-muted" strokeWidth={1.75} aria-hidden="true" />
        <span>{t("deadlineUnconfirmed")}</span>
      </Badge>
    );
  }

  if (daysRemaining <= 1) {
    const label = daysRemaining <= 0 ? t("deadlineClosesToday") : t("deadlineClosesTomorrow");
    return (
      <Badge variant="danger" className={cn("tabular-mono", className)}>
        <AlertCircle className="h-3.5 w-3.5 text-danger" strokeWidth={1.75} aria-hidden="true" />
        <span>
          {label}
          {formattedDate ? ` · ${formattedDate}` : ""}
        </span>
      </Badge>
    );
  }

  if (daysRemaining <= 7) {
    return (
      <Badge variant="warning" className={cn("tabular-mono", className)}>
        <Clock className="h-3.5 w-3.5 text-warning" strokeWidth={1.75} aria-hidden="true" />
        <span>
          {t("deadlineClosesInDays", { days: daysRemaining })}
          {formattedDate ? ` · ${formattedDate}` : ""}
        </span>
      </Badge>
    );
  }

  return (
    <Badge variant="neutral" className={cn("tabular-mono", className)}>
      <Clock className="h-3.5 w-3.5 text-text-muted" strokeWidth={1.75} aria-hidden="true" />
      <span>
        {t("deadlineClosesInDays", { days: daysRemaining })}
        {formattedDate ? ` · ${formattedDate}` : ""}
      </span>
    </Badge>
  );
}
