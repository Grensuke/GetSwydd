"use client";

import { useTranslations } from "next-intl";

import { cn } from "@/lib/utils";

export interface FitRingProps {
  score: number;
  size?: "sm" | "md";
  showLabel?: boolean;
  className?: string;
}

function getFitTone(score: number): {
  strokeClass: string;
  textClass: string;
  labelKey: "fitHigh" | "fitGood" | "fitLook";
} {
  if (score >= 75) {
    return { strokeClass: "stroke-success", textClass: "text-success-text", labelKey: "fitHigh" };
  }
  if (score >= 50) {
    return { strokeClass: "stroke-accent", textClass: "text-accent", labelKey: "fitGood" };
  }
  return { strokeClass: "stroke-text-muted", textClass: "text-text-muted", labelKey: "fitLook" };
}

export function FitRing({ score, size = "md", showLabel = false, className }: FitRingProps) {
  const t = useTranslations("matches");
  const clamped = Math.max(0, Math.min(100, Math.round(score)));
  const dim = size === "sm" ? 44 : 56;
  const radius = size === "sm" ? 18 : 23;
  const strokeWidth = size === "sm" ? 4 : 4.5;
  const circumference = 2 * Math.PI * radius;
  const targetOffset = circumference * (1 - clamped / 100);
  const tone = getFitTone(clamped);
  const label = t(tone.labelKey);

  return (
    <div className={cn("inline-flex items-center gap-2.5", className)}>
      <div
        className="relative shrink-0"
        style={{ width: dim, height: dim }}
        role="img"
        aria-label={t("fitScoreAria", { score: clamped, label })}
      >
        <svg width={dim} height={dim} viewBox={`0 0 ${dim} ${dim}`} className="-rotate-90">
          <circle
            cx={dim / 2}
            cy={dim / 2}
            r={radius}
            fill="none"
            className="stroke-border"
            strokeWidth={strokeWidth}
          />
          <circle
            cx={dim / 2}
            cy={dim / 2}
            r={radius}
            fill="none"
            className={cn(
              tone.strokeClass,
              "transition-[stroke-dashoffset] duration-500 ease-out motion-reduce:transition-none",
            )}
            strokeWidth={strokeWidth}
            strokeLinecap="round"
            strokeDasharray={circumference}
            strokeDashoffset={targetOffset}
          />
        </svg>
        <span
          className={cn(
            "tabular-mono absolute inset-0 flex items-center justify-center font-semibold",
            size === "sm" ? "text-[14px]" : "text-[16px]",
            tone.textClass,
          )}
        >
          {clamped}
        </span>
      </div>
      {showLabel ? <span className={cn("text-[12px] font-medium", tone.textClass)}>{label}</span> : null}
    </div>
  );
}
