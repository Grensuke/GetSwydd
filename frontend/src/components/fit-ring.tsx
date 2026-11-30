"use client";

import { motion } from "motion/react";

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
  label: string;
} {
  if (score >= 75) {
    return { strokeClass: "stroke-success", textClass: "text-success-text", label: "High fit" };
  }
  if (score >= 50) {
    return { strokeClass: "stroke-accent", textClass: "text-accent", label: "Good fit" };
  }
  return { strokeClass: "stroke-text-muted", textClass: "text-text-muted", label: "Worth a look" };
}

export function FitRing({ score, size = "md", showLabel = false, className }: FitRingProps) {
  const clamped = Math.max(0, Math.min(100, Math.round(score)));
  const dim = size === "sm" ? 44 : 56;
  const radius = size === "sm" ? 18 : 23;
  const strokeWidth = size === "sm" ? 4 : 4.5;
  const circumference = 2 * Math.PI * radius;
  const targetOffset = circumference * (1 - clamped / 100);
  const tone = getFitTone(clamped);

  return (
    <div className={cn("inline-flex items-center gap-2.5", className)}>
      <div
        className="relative shrink-0"
        style={{ width: dim, height: dim }}
        role="img"
        aria-label={`Fit score ${clamped} out of 100 (${tone.label})`}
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
          <motion.circle
            cx={dim / 2}
            cy={dim / 2}
            r={radius}
            fill="none"
            className={tone.strokeClass}
            strokeWidth={strokeWidth}
            strokeLinecap="round"
            strokeDasharray={circumference}
            initial={{ strokeDashoffset: circumference }}
            animate={{ strokeDashoffset: targetOffset }}
            transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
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
      {showLabel ? <span className={cn("text-[12px] font-medium", tone.textClass)}>{tone.label}</span> : null}
    </div>
  );
}
