"use client";

import {
  ArrowRight,
  CheckCircle2,
  FileCheck2,
  SlidersHorizontal,
  Sparkles,
  UploadCloud,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { OnboardingWorkspace } from "@/components/onboarding-workspace";
import { ParsingReveal } from "@/components/parsing-reveal";
import { PreferencesForm } from "@/components/preferences-form";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  apiClient,
  extractApiError,
  type PreferencesPublic,
  type ProfilePublic,
  type ProfileWorkspaceStatePublic,
  type ResumeDetail,
  type ResumePublic,
} from "@/lib/api-client";
import { cn } from "@/lib/utils";

type StepId = "upload" | "reveal" | "review" | "preferences" | "ready";

const STEPS: { id: StepId; label: string; icon: typeof UploadCloud }[] = [
  { id: "upload", label: "1. Upload", icon: UploadCloud },
  { id: "reveal", label: "2. Parsing reveal", icon: Sparkles },
  { id: "review", label: "3. Review & confirm", icon: FileCheck2 },
  { id: "preferences", label: "4. Preferences", icon: SlidersHorizontal },
  { id: "ready", label: "5. Ready", icon: CheckCircle2 },
];

export function OnboardingStepper({
  initialResumes,
  initialSelectedDetail,
  initialProfileState,
  initialPreferences,
  timezone,
}: {
  initialResumes: ResumePublic[];
  initialSelectedDetail: ResumeDetail | null;
  initialProfileState: ProfileWorkspaceStatePublic;
  initialPreferences: PreferencesPublic | null;
  timezone: string;
}) {
  const [step, setStep] = useState<StepId>("upload");
  const [selectedResume, setSelectedResume] = useState<ResumeDetail | null>(initialSelectedDetail);
  const [profileState, setProfileState] = useState<ProfileWorkspaceStatePublic>(initialProfileState);
  const [preferences, setPreferences] = useState<PreferencesPublic | null>(initialPreferences);
  const [confirmingQuick, setConfirmingQuick] = useState(false);

  const activeOrDraft: ProfilePublic | null = profileState.draft ?? profileState.active ?? null;
  const isResumeReadyForProfile =
    selectedResume?.status === "needs_review" || selectedResume?.status === "confirmed";

  useEffect(() => {
    if (!isResumeReadyForProfile && step !== "reveal" && step !== "review") {
      return;
    }
    let cancelled = false;
    async function load() {
      const { data, response } = await apiClient.GET("/api/v1/profile/state");
      if (!cancelled && response.ok && data) {
        setProfileState(data);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [isResumeReadyForProfile, selectedResume?.id, step]);

  async function handleQuickConfirm() {
    if (!activeOrDraft) return;
    setConfirmingQuick(true);
    const { data, error, response } = await apiClient.POST("/api/v1/profile/confirm", {
      body: { profile_id: activeOrDraft.id },
    });
    setConfirmingQuick(false);
    if (error || !response.ok || !data) {
      const parsed = extractApiError(error, response.status);
      toast.error(parsed.message);
      return;
    }
    setProfileState({ active: data.profile, draft: null });
    toast.success(`Profile v${data.profile.version_number} confirmed for job matching.`);
    setStep("preferences");
  }

  const suggestedGradYear =
    (activeOrDraft?.profile.education ?? [])
      .map((ed) => ed.end_year)
      .find((yr): yr is number => typeof yr === "number") ?? null;

  return (
    <div className="space-y-6">
      {/* Horizontal 5-step indicator */}
      <nav aria-label="Onboarding steps" className="overflow-x-auto pb-1">
        <ol className="flex min-w-max items-center gap-2">
          {STEPS.map((item) => {
            const Icon = item.icon;
            const current = step === item.id;
            const completed =
              (item.id === "upload" && Boolean(isResumeReadyForProfile || activeOrDraft)) ||
              (item.id === "reveal" && Boolean(activeOrDraft)) ||
              (item.id === "review" && Boolean(profileState.active?.confirmed_by_user)) ||
              (item.id === "preferences" && Boolean(preferences?.is_saved));

            return (
              <li key={item.id}>
                <button
                  type="button"
                  onClick={() => setStep(item.id)}
                  className={cn(
                    "inline-flex min-h-[44px] items-center gap-2 rounded-[8px] border px-3.5 text-[13px] font-medium transition-colors cursor-pointer",
                    current
                      ? "border-accent bg-accent-soft text-accent"
                      : completed
                        ? "border-success/25 bg-success-soft text-success-text"
                        : "border-border bg-surface text-text-muted hover:text-text",
                  )}
                >
                  <Icon className="h-4 w-4 shrink-0" strokeWidth={1.75} />
                  <span>{item.label}</span>
                </button>
              </li>
            );
          })}
        </ol>
      </nav>

      {step === "upload" ? (
        <div className="space-y-5">
          {activeOrDraft ? (
            <Card className="border-accent/25 bg-accent-soft/40">
              <CardContent className="flex flex-col gap-3 pt-5 sm:flex-row sm:items-center sm:justify-between">
                <div className="space-y-0.5">
                  <p className="text-[14px] font-semibold text-text">
                    Structured profile v{activeOrDraft.version_number} extracted (
                    {(activeOrDraft.skills ?? []).length} skills)
                  </p>
                  <p className="text-[13px] text-text-muted">
                    View the animated parsing reveal or review evidence links and preferences next.
                  </p>
                </div>
                <Button type="button" size="sm" onClick={() => setStep("reveal")}>
                  View parsing reveal
                  <ArrowRight className="h-4 w-4" strokeWidth={1.75} />
                </Button>
              </CardContent>
            </Card>
          ) : null}

          <OnboardingWorkspace
            initialResumes={initialResumes}
            initialSelectedDetail={initialSelectedDetail}
            onSelectedChange={setSelectedResume}
          />
        </div>
      ) : null}

      {step === "reveal" ? (
        <ParsingReveal
          resumeStatus={selectedResume?.status ?? null}
          profile={activeOrDraft}
          onContinueToReview={() => setStep("review")}
          onContinueToPreferences={() => setStep("preferences")}
        />
      ) : null}

      {step === "review" ? (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <CardTitle className="text-[18px]">Review &amp; confirm profile</CardTitle>
              {profileState.active?.confirmed_by_user && !profileState.draft ? (
                <Badge variant="success">Confirmed &amp; active</Badge>
              ) : (
                <Badge variant="warning">Pending confirmation</Badge>
              )}
            </div>
            <CardDescription>
              Open the two-pane evidence editor to verify dates, edit skills, or discard drafts
              before confirming.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {activeOrDraft ? (
              <>
                <div className="rounded-[10px] border border-border bg-surface-muted p-4 text-[14px]">
                  <p className="font-medium text-text">
                    {activeOrDraft.profile.contact.full_name || "Extracted candidate"} ·{" "}
                    <span className="font-mono text-[13px] text-text-muted">
                      v{activeOrDraft.version_number}
                    </span>
                  </p>
                  <p className="mt-1 text-[13px] text-text-muted">
                    {(activeOrDraft.skills ?? []).length} extracted skills ·{" "}
                    {(activeOrDraft.profile.projects ?? []).length} projects ·{" "}
                    {(activeOrDraft.profile.experience ?? []).length} experiences
                  </p>
                </div>

                <div className="flex flex-wrap gap-3">
                  <Link href="/profile">
                    <Button type="button">Open evidence-linked editor</Button>
                  </Link>
                  <Button
                    type="button"
                    variant="outline"
                    disabled={confirmingQuick}
                    onClick={handleQuickConfirm}
                  >
                    {confirmingQuick ? "Confirming..." : "Confirm as-is & continue"}
                  </Button>
                </div>
              </>
            ) : (
              <div className="space-y-3">
                <p className="text-[14px] text-text-muted">
                  Upload and extract a resume first to review your structured profile.
                </p>
                <Button type="button" variant="outline" onClick={() => setStep("upload")}>
                  Back to upload
                </Button>
              </div>
            )}
          </CardContent>
        </Card>
      ) : null}

      {step === "preferences" ? (
        <PreferencesForm
          initialPreferences={preferences}
          timezone={timezone}
          suggestedGradYear={suggestedGradYear}
          submitLabel="Save & finish setup"
          onSaved={(saved) => {
            setPreferences(saved);
            setStep("ready");
          }}
        />
      ) : null}

      {step === "ready" ? (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-[20px]">
              <CheckCircle2 className="h-5 w-5 text-success" strokeWidth={2} />
              You&apos;re ready for matching
            </CardTitle>
            <CardDescription>
              Your resume, structured profile, and opportunity preferences are saved.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-3">
            <Link href="/matches">
              <Button>Browse matches</Button>
            </Link>
            <Link href="/dashboard">
              <Button variant="outline">Overview dashboard</Button>
            </Link>
            <Link href="/profile">
              <Button variant="outline">Review or edit profile</Button>
            </Link>
            <Link href="/settings">
              <Button variant="ghost">Manage preferences</Button>
            </Link>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
