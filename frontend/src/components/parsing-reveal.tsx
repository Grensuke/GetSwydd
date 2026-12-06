"use client";

import {
  CheckCircle2,
  Loader2,
  Sparkles,
  Wand2,
} from "lucide-react";
import { motion, MotionConfig } from "motion/react";

import type { ProfilePublic } from "@/lib/api-client";
import { SKILL_CATEGORY_LABELS } from "@/lib/schemas/profile";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

const PARSING_STAGES = [
  { id: "uploaded", label: "Reading resume text & links cleanly" },
  { id: "parsing", label: "Structuring education, projects & experience" },
  { id: "skills", label: "Verifying skill evidence snippets & normalizing" },
] as const;

export function ParsingReveal({
  resumeStatus,
  profile,
  onContinueToReview,
  onContinueToPreferences,
}: {
  resumeStatus: string | null;
  profile: ProfilePublic | null;
  onContinueToReview: () => void;
  onContinueToPreferences: () => void;
}) {
  const isInProgress = resumeStatus === "uploaded" || resumeStatus === "parsing";
  const skills = profile?.skills ?? [];

  const grouped = Object.entries(SKILL_CATEGORY_LABELS)
    .map(([category, label]) => ({
      category,
      label,
      items: skills.filter((sk) => sk.category === category),
    }))
    .filter((group) => group.items.length > 0);

  return (
    <MotionConfig reducedMotion="user">
      <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Wand2 className="h-5 w-5 text-accent" strokeWidth={1.75} />
            <CardTitle className="text-[18px]">
              {profile
                ? `We found ${skills.length} skills across ${grouped.length} area${grouped.length === 1 ? "" : "s"}`
                : "Parsing your resume"}
            </CardTitle>
          </div>
          {profile ? (
            <Badge variant="success">
              <CheckCircle2 className="h-3.5 w-3.5" strokeWidth={1.75} />
              Ready for review
            </Badge>
          ) : (
            <Badge variant="accent">
              <Loader2 className="h-3.5 w-3.5 animate-spin" strokeWidth={1.75} />
              Processing
            </Badge>
          )}
        </div>
        <CardDescription>
          Every extracted skill is anchored to an exact line from your resume.
        </CardDescription>
      </CardHeader>

      <CardContent className="space-y-5" aria-live="polite">
        <ol className="space-y-2.5">
          {PARSING_STAGES.map((stage, idx) => {
            const done = Boolean(profile) || (resumeStatus === "parsing" && idx === 0);
            const active =
              !done &&
              isInProgress &&
              ((resumeStatus === "uploaded" && idx === 0) ||
                (resumeStatus === "parsing" && idx === 1));
            return (
              <li
                key={stage.id}
                className="flex items-center gap-3 rounded-[8px] border border-border bg-surface-muted px-3.5 py-2.5 text-[14px]"
              >
                {done ? (
                  <CheckCircle2 className="h-4 w-4 shrink-0 text-success" strokeWidth={2} />
                ) : active ? (
                  <Loader2 className="h-4 w-4 shrink-0 animate-spin text-accent" strokeWidth={2} />
                ) : (
                  <span className="h-4 w-4 shrink-0 rounded-full border border-border bg-surface" />
                )}
                <span className={done ? "font-medium text-text" : "text-text-muted"}>
                  {stage.label}
                </span>
              </li>
            );
          })}
        </ol>

        {profile && grouped.length > 0 ? (
          <div className="space-y-3 rounded-[10px] border border-border bg-bg p-4">
            {grouped.map((group, groupIdx) => (
              <div key={group.category} className="space-y-1.5">
                <p className="text-[12px] font-medium tracking-[0.04em] uppercase text-text-muted">
                  {group.label}
                </p>
                <div className="flex flex-wrap gap-2">
                  {group.items.map((skill, itemIdx) => (
                    <motion.span
                      key={skill.id}
                      initial={{ opacity: 0, scale: 0.94, y: 4 }}
                      animate={{ opacity: 1, scale: 1, y: 0 }}
                      transition={{
                        duration: 0.14,
                        delay: Math.min(0.18, (groupIdx * 4 + itemIdx) * 0.02),
                        ease: "easeOut",
                      }}
                      className={
                        skill.source === "inferred"
                          ? "inline-flex items-center gap-1 rounded-full border border-dashed border-border bg-surface px-2.5 py-1 text-[12px] font-medium text-text"
                          : "inline-flex items-center gap-1 rounded-full border border-accent/20 bg-accent-soft px-2.5 py-1 text-[12px] font-medium text-accent"
                      }
                    >
                      <span>{skill.normalized_name || skill.raw_name}</span>
                      {skill.source === "inferred" ? (
                        <Sparkles className="h-3 w-3 text-warning" strokeWidth={1.75} />
                      ) : null}
                    </motion.span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        ) : null}

        {profile ? (
          <div className="flex flex-wrap gap-3">
            <Button type="button" onClick={onContinueToReview}>
              Review &amp; confirm profile
            </Button>
            <Button type="button" variant="outline" onClick={onContinueToPreferences}>
              Set job preferences next
            </Button>
          </div>
        ) : null}
      </CardContent>
    </Card>
    </MotionConfig>
  );
}
