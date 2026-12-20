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
import { useTranslations } from "next-intl";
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

const STEP_KEYS: Record<StepId, "stepUpload" | "stepReveal" | "stepReview" | "stepPreferences" | "stepReady"> = {
  upload: "stepUpload",
  reveal: "stepReveal",
  review: "stepReview",
  preferences: "stepPreferences",
  ready: "stepReady",
};

const STEPS: { id: StepId; icon: typeof UploadCloud }[] = [
  { id: "upload", icon: UploadCloud },
  { id: "reveal", icon: Sparkles },
  { id: "review", icon: FileCheck2 },
  { id: "preferences", icon: SlidersHorizontal },
  { id: "ready", icon: CheckCircle2 },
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
  const t = useTranslations("onboardingPage");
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
    toast.success(t("profileConfirmedToast", { version: data.profile.version_number }));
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
                  <span>{t(STEP_KEYS[item.id])}</span>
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
                    {t("extractedBannerTitle", {
                      version: activeOrDraft.version_number,
                      count: (activeOrDraft.skills ?? []).length,
                    })}
                  </p>
                  <p className="text-[13px] text-text-muted">{t("extractedBannerDesc")}</p>
                </div>
                <Button type="button" size="sm" onClick={() => setStep("reveal")}>
                  {t("viewRevealBtn")}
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
              <CardTitle className="text-[18px]">{t("reviewConfirmTitle")}</CardTitle>
              {profileState.active?.confirmed_by_user && !profileState.draft ? (
                <Badge variant="success">{t("confirmedActiveBadge")}</Badge>
              ) : (
                <Badge variant="warning">{t("pendingConfirmBadge")}</Badge>
              )}
            </div>
            <CardDescription>{t("reviewConfirmDesc")}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {activeOrDraft ? (
              <>
                <div className="rounded-[10px] border border-border bg-surface-muted p-4 text-[14px]">
                  <p className="font-medium text-text">
                    {activeOrDraft.profile.contact.full_name || t("extractedCandidateFallback")} ·{" "}
                    <span className="font-mono text-[13px] text-text-muted">
                      v{activeOrDraft.version_number}
                    </span>
                  </p>
                  <p className="mt-1 text-[13px] text-text-muted">
                    {t("profileSummaryStats", {
                      skills: (activeOrDraft.skills ?? []).length,
                      projects: (activeOrDraft.profile.projects ?? []).length,
                      experiences: (activeOrDraft.profile.experience ?? []).length,
                    })}
                  </p>
                </div>

                <div className="flex flex-wrap gap-3">
                  <Link href="/profile">
                    <Button type="button">{t("openEditorBtn")}</Button>
                  </Link>
                  <Button
                    type="button"
                    variant="outline"
                    disabled={confirmingQuick}
                    onClick={handleQuickConfirm}
                  >
                    {confirmingQuick ? t("confirmingBtn") : t("confirmAsIsBtn")}
                  </Button>
                </div>
              </>
            ) : (
              <div className="space-y-3">
                <p className="text-[14px] text-text-muted">{t("uploadFirstDesc")}</p>
                <Button type="button" variant="outline" onClick={() => setStep("upload")}>
                  {t("backToUploadBtn")}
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
          submitLabel={t("prefsSubmitLabel")}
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
              {t("readyTitle")}
            </CardTitle>
            <CardDescription>{t("readyDesc")}</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-3">
            <Link href="/matches">
              <Button>{t("browseMatchesBtn")}</Button>
            </Link>
            <Link href="/dashboard">
              <Button variant="outline">{t("overviewDashBtn")}</Button>
            </Link>
            <Link href="/profile">
              <Button variant="outline">{t("reviewProfileBtn")}</Button>
            </Link>
            <Link href="/settings">
              <Button variant="ghost">{t("managePrefsBtn")}</Button>
            </Link>
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
